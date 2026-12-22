"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from .config import Config, DEFAULT_CONFIG_PATH
from .pipeline import (
    apply_feedback,
    find_similar_to_work,
    flag_survival_report,
    polarity_report,
    run_digest,
    run_reconciliation,
    score_accuracy_report,
    validation_calibration,
)


# Topic packs for `init`: preset name -> (categories, default interests).
TOPIC_PACKS: dict[str, tuple[list[str], str]] = {
    "finance": (
        ["q-fin.*", "econ.EM"],
        "Quantitative finance: asset pricing, portfolio and risk management, "
        "market microstructure, econometrics, and systematic trading strategies.",
    ),
    "econ": (
        ["econ.*", "q-fin.EC"],
        "Economics research: econometrics, applied micro and macro, market "
        "design, and policy evaluation.",
    ),
    "ml": (
        ["cs.LG", "cs.CL", "stat.ML"],
        "Machine learning methods for natural language processing, with an "
        "interest in retrieval, embeddings, and practical model evaluation.",
    ),
    "bio": (
        ["q-bio.*"],
        "Quantitative biology: genomics, computational neuroscience, and "
        "biomolecular modelling.",
    ),
}


def build_init_config(
    preset: str | None = None,
    *,
    interests: str | None = None,
    categories: list[str] | None = None,
) -> Config:
    """Pure decision core of `paperpulse init`: answers in, Config out."""
    config = Config()
    if preset is not None:
        pack_categories, pack_interests = TOPIC_PACKS[preset]
        config.categories = list(pack_categories)
        config.interests = pack_interests
    if categories:
        config.categories = list(categories)
    if interests:
        config.interests = interests
    return config


def _init_wizard() -> Config:
    """Interactive init: two questions, Enter accepts the defaults."""
    from rich.console import Console
    from rich.prompt import Prompt
    from rich.table import Table

    console = Console()
    table = Table(title="Topic packs", show_lines=False)
    table.add_column("pack")
    table.add_column("arXiv categories")
    for name, (cats, _) in TOPIC_PACKS.items():
        table.add_row(name, " ".join(cats))
    table.add_row("custom", "type your own")
    console.print(table)

    choice = Prompt.ask(
        "Topic pack", choices=[*TOPIC_PACKS, "custom"], default="ml", console=console
    )
    categories = None
    if choice == "custom":
        raw = Prompt.ask(
            "arXiv categories (space-separated)", default="cs.LG cs.CL", console=console
        )
        categories = raw.split()
        preset = None
    else:
        preset = choice
    default_interests = TOPIC_PACKS[choice][1] if choice in TOPIC_PACKS else Config().interests
    interests = Prompt.ask(
        "Describe your interests (one sentence)",
        default=default_interests,
        console=console,
    )
    return build_init_config(preset, interests=interests, categories=categories)


def _cmd_init(args: argparse.Namespace) -> int:
    if DEFAULT_CONFIG_PATH.exists() and not args.force:
        print(f"{DEFAULT_CONFIG_PATH} already exists (use --force to overwrite).")
        return 1

    if args.preset:
        config = build_init_config(args.preset)
    elif sys.stdin.isatty() and sys.stdout.isatty():
        config = _init_wizard()
    else:
        config = Config()  # non-interactive starter file, as before

    if args.seed_avoid:
        text = Path(args.seed_avoid).read_text(encoding="utf-8")
        topics = [t.strip() for t in re.split(r"[,\n]", text) if t.strip()]
        config.avoid_topics = topics
    path = config.save()

    from rich.console import Console
    from rich.panel import Panel

    Console().print(
        Panel(
            f"Wrote [bold]{path}[/bold] "
            f"({', '.join(config.categories)}).\n"
            f"Next: [bold cyan]paperpulse run[/bold cyan]",
            title="paperpulse init",
        )
    )
    if args.seed_avoid:
        print(f"Seeded {len(config.avoid_topics)} avoid_topics from {args.seed_avoid}.")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    from rich.console import Console

    config = Config.load(args.config)
    if args.top_n:
        config.top_n = args.top_n
    if args.categories:
        config.categories = args.categories
    if args.source:
        config.source = args.source
    if args.llm:
        config.use_llm = True
    if args.online:
        config.trust_online = True
    if args.full_text:
        config.full_text = True

    # --no-diff always wins; for --format json the diff prose has nowhere to
    # go (json output is result.ranked/contradictions, not result.markdown),
    # so skip computing it rather than pay for a second pipeline run unused.
    include_diff = not args.no_diff and args.format == "markdown"

    # Progress goes to stderr so `paperpulse run > digest.md` stays clean.
    err = Console(stderr=True)
    if err.is_terminal:
        with err.status("Starting…") as status:
            result = run_digest(
                config,
                user=args.user,
                skip_seen=not args.include_seen,
                dry_run=args.dry_run,
                on_stage=status.update,
                include_diff=include_diff,
            )
    else:
        result = run_digest(
            config,
            user=args.user,
            skip_seen=not args.include_seen,
            dry_run=args.dry_run,
            on_stage=lambda msg: print(msg, file=sys.stderr),
            include_diff=include_diff,
        )

    if args.format == "json":
        from .serialize import digest_to_dict

        print(json.dumps(digest_to_dict(result), indent=2))
    else:
        print(result.markdown)
        if result.contradictions and not args.dry_run:
            print("\n### Possible contradictions in today's batch\n", file=sys.stderr)
            for pair in result.contradictions[:5]:
                print(
                    f"- ({pair.similarity:.2f}) {pair.a.title!r} vs {pair.b.title!r}",
                    file=sys.stderr,
                )
    if result.path:
        print(f"\nSaved digest to {result.path}", file=sys.stderr)
    return 0


def _cmd_feedback(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    if not args.like and not args.dislike:
        print("Nothing to do: pass --like and/or --dislike with paper ids.")
        return 1
    profile = apply_feedback(
        config, args.like or [], args.dislike or [], user=args.user, reason=args.reason
    )
    print(
        f"Profile '{args.user}' updated from {len(args.like or [])} likes and "
        f"{len(args.dislike or [])} dislikes "
        f"({profile.n_feedback} feedback signals total)."
    )
    if args.reason in ("crowded", "weak-result", "already-tried"):
        if config.topics_db:
            print(f"Also logged {len(args.dislike or [])} dislike(s) to {config.topics_db}.")
        else:
            print("Set `topics_db` in paperpulse.yaml to also log this reason.")
    return 0


def _cmd_similar(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    results = find_similar_to_work(config, args.path, top_n=args.top_n)
    if not results:
        print("No papers fetched to compare against.")
        return 1
    print(f"Papers most similar to {args.path}:\n")
    for r in results:
        print(f"  {r.score:.3f}  {r.paper.title}  ({r.paper.id})")
    return 0


def _cmd_alpha(args: argparse.Namespace) -> int:
    """Today's papers as alpha cards: what each one actually claims, and what
    you'd need to replicate it."""
    from rich.console import Console
    from rich.table import Table

    config = Config.load(args.config)
    config.alpha_cards = True
    if args.top_n:
        config.top_n = args.top_n
    if args.full_text:
        config.full_text = True

    err = Console(stderr=True)
    on_stage = (lambda msg: None) if args.quiet else lambda msg: err.print(f"[dim]{msg}[/dim]")
    result = run_digest(config, dry_run=True, on_stage=on_stage)

    table = Table(title="Alpha cards", show_lines=True)
    table.add_column("paper", max_width=44)
    table.add_column("testable", justify="center")
    table.add_column("reported")
    table.add_column("data")
    table.add_column("period")

    rows = 0
    for item in result.ranked:
        card = item.alpha
        if card is None:
            continue
        if args.min_testability and card.testability_score < args.min_testability:
            continue
        colour = {"strong": "green", "partial": "yellow"}.get(card.testability, "dim")
        table.add_row(
            item.paper.title,
            f"[{colour}]{card.testability} {card.testability_score}/4[/{colour}]",
            ", ".join(card.effects) or "—",
            ", ".join(card.data_sources) or "—",
            card.period or "—",
        )
        rows += 1

    console = Console()
    if not rows:
        console.print(
            "No paper in today's batch makes a market claim at the requested "
            "testability. Try `--min-testability 1`."
        )
        return 0
    console.print(table)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    """Today's digest as BibTeX -- drop straight into Zotero/Mendeley/EndNote
    or a LaTeX bibliography instead of copy-pasting titles by hand."""
    from .export import digest_to_bibtex

    config = Config.load(args.config)
    if args.top_n:
        config.top_n = args.top_n

    on_stage = (lambda _msg: None) if args.quiet else lambda msg: print(msg, file=sys.stderr)
    result = run_digest(config, dry_run=True, on_stage=on_stage)

    if not result.ranked:
        print("No papers in today's batch to export.", file=sys.stderr)
        return 0

    bibtex = digest_to_bibtex(result.ranked)
    if args.output:
        Path(args.output).write_text(bibtex, encoding="utf-8")
        print(f"Wrote {len(result.ranked)} entries to {args.output}", file=sys.stderr)
    else:
        print(bibtex)
    return 0



def _cmd_sources(_: argparse.Namespace) -> int:
    from .sources import available

    print("Available sources:", ", ".join(available()))
    return 0


def _cmd_note(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    if not config.community_db:
        print("Set `community_db` in paperpulse.yaml to use notes.")
        return 1
    from .community import CommunityDB

    db = CommunityDB(config.community_db)
    try:
        if args.text:
            db.add_note(args.paper_id, args.text, user=args.user)
            print(f"Noted on {args.paper_id}.")
        else:
            notes = db.get_notes(args.paper_id)
            if not notes:
                print(f"No notes on {args.paper_id}.")
            for n in notes:
                print(f"[{n['created_at']}] {n['user']}: {n['note']}")
    finally:
        db.close()
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    """Load arXiv papers and their cards into the Postgres warehouse."""
    from datetime import date, timedelta

    from .warehouse import AREAS, connect, ingest_area
    from .warehouse.load import fetch_arxiv, read_atom_file

    end = args.end or date.today()
    start = args.start or end - timedelta(days=args.days)
    path = args.from_file
    fetch = (lambda *_: read_atom_file(path)) if path else fetch_arxiv

    failed = 0
    with connect() as conn:
        for area in args.area or list(AREAS):
            try:
                result = ingest_area(
                    conn, area, start, end, max_results=args.max_results, fetch=fetch
                )
            except Exception as exc:
                # One broken area must not block the others, but the command
                # still fails so the scheduler notices.
                print(f"{area}: FAILED ({type(exc).__name__}: {exc})", file=sys.stderr)
                failed += 1
                continue
            note = " (hit the row limit; use a shorter window)" if result.truncated else ""
            print(
                f"{area}: fetched {result.fetched}, new {result.new}, "
                f"rejected {result.rejected}{note}"
            )
    return 1 if failed else 0


def _cmd_digest(args: argparse.Namespace) -> int:
    """Write today's digest from the warehouse."""
    from datetime import datetime, timezone

    from .warehouse import connect
    from .warehouse.digest import write_digest

    today = datetime.now(timezone.utc).date()
    with connect() as conn:
        path, count = write_digest(
            conn, args.out, today, days=args.days, per_area=args.per_area
        )
    print(f"Saved {count} papers to {path}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .api import serve

    serve(host=args.host, port=args.port, config_path=args.config)
    return 0


def _cmd_factors_add(args: argparse.Namespace) -> int:
    from .topics import TopicLog

    config = Config.load(args.config)
    db_path = config.topics_db or "paperpulse_topics.db"
    log = TopicLog(db_path)
    try:
        log.add(
            args.name,
            aliases=args.aliases.split(",") if args.aliases else [],
            source=args.source,
            result=args.result,
            region=args.region or "",
            notes=args.notes or "",
        )
    finally:
        log.close()
    print(f"Logged '{args.name}' ({args.source}, {args.result}) to {db_path}.")
    return 0


def _cmd_factors_check(args: argparse.Namespace) -> int:
    """F2: run today's digest and report new evidence on tracked dead/weak
    factors -- "new" meaning not seen (matched) in the last 7 days."""
    from .pipeline import new_factor_evidence

    config = Config.load(args.config)
    if not config.topics_db:
        print("Set `topics_db` in paperpulse.yaml to use `factors check`.")
        return 1

    result = run_digest(config, dry_run=True)
    found = new_factor_evidence(config, result.ranked, mark=True)
    for entry, item in found:
        print(f"New evidence on '{entry.name}' ({entry.result}): {item.paper.title}")
    if not found:
        print("No new evidence on tracked dead/weak factors in today's batch.")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    """What changed since the last recorded run for this category set."""
    from .pipeline import diff_digest

    config = Config.load(args.config)
    diff = diff_digest(config, mark=args.mark)

    if diff.is_first_run:
        print(
            "No previous snapshot for these categories yet -- run `paperpulse run` "
            "once to record a baseline, then diff against it."
        )
        return 0

    print(f"Changes since {diff.since[:19]} ({', '.join(sorted(config.categories))}):\n")

    print(f"New papers ({len(diff.new_papers)}):")
    for item in diff.new_papers:
        badge = f" [{item.trust.badge}]" if item.trust else ""
        print(f"  - {item.paper.title}{badge}")
    if not diff.new_papers:
        print("  (none)")

    print(f"\nFresh evidence on tracked dead/weak factors ({len(diff.factor_evidence)}):")
    for entry, item in diff.factor_evidence:
        print(f"  - {entry.name} ({entry.result}): {item.paper.title}")
    if not diff.factor_evidence:
        print("  (none)")

    print(f"\nContradictions that flipped ({len(diff.polarity_flips)}):")
    for _a, _b, note in diff.polarity_flips:
        print(f"  - {note}")
    if not diff.polarity_flips:
        print("  (none)")
    return 0


def _cmd_score_accuracy(args: argparse.Namespace) -> int:
    """Cross-reference liked/disliked papers against their logged trust badge."""
    config = Config.load(args.config)
    report = score_accuracy_report(config, user=args.user)

    if "error" in report:
        print(report["error"])
        return 1

    print(f"Trust-score accuracy for user '{report['user']}':\n")
    counts = report["counts_by_badge"]
    rates = report["like_rate_by_badge"]
    if not counts:
        print("  No liked/disliked papers have a logged trust report yet.")
    for badge in sorted(counts, key=lambda b: rates.get(b, 0), reverse=True):
        print(f"  {badge:<8} like-rate {rates[badge]:.0%}  ({counts[badge]} rated)")
    if report["n_unscored"]:
        print(f"\n  ({report['n_unscored']} liked/disliked id(s) had no logged trust report.)")
    return 0


def _cmd_factors_list(args: argparse.Namespace) -> int:
    from .topics import TopicLog

    config = Config.load(args.config)
    db_path = config.topics_db or "paperpulse_topics.db"
    log = TopicLog(db_path)
    try:
        entries = log.all()
    finally:
        log.close()
    if not entries:
        print(f"No topics logged yet in {db_path}.")
        return 0
    for e in entries:
        aliases = f" [{', '.join(e.aliases)}]" if e.aliases else ""
        region = f" region={e.region}" if e.region else ""
        logged = f" (logged {e.created_at[:10]})" if e.created_at else ""
        print(f"- {e.name}{aliases}: {e.source}/{e.result}{region}{logged} {e.notes}")
    return 0


def _cmd_reconcile(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    report = run_reconciliation(config)
    if "error" in report:
        print(report["error"])
        return 1
    hits = report["hits"]
    total = sum(len(v) for v in hits.values())
    print(f"Reconciliation complete: {total} new outcome(s) recorded.\n")
    for source, items in hits.items():
        if items:
            print(f"  {source} ({len(items)}):")
            for h in items[:10]:
                print(f"    - {h.get('paper_id', '')}: {h.get('outcome', '')}")
    stats = report.get("stats", {})
    print(f"\nLedger: {stats.get('total_papers', 0)} papers, "
          f"{stats.get('papers_with_outcomes', 0)} with outcomes.")
    return 0


def _cmd_calibration(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    report = validation_calibration(
        config, outcome_filter=args.outcome or None
    )
    if "error" in report:
        print(report["error"])
        return 1
    print(f"Calibration report ({report['total_papers']} papers, "
          f"{report['total_outcomes']} with outcomes, "
          f"base rate {report['base_rate']:.2%}):\n")
    for b in report["buckets"]:
        print(f"  {b['badge']:<8}  "
              f"outcome rate {b['outcome_rate']:.2%}  "
              f"lift {b['lift']:.1f}x  "
              f"Brier {b['brier']:.4f}  "
              f"({b['with_outcome']}/{b['total']})")
    if report["outcome_types"]:
        print(f"\nOutcome types: {report['outcome_types']}")
    return 0


def _cmd_polarity(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    report = polarity_report(config)
    if "error" in report:
        print(report["error"])
        return 1
    stats = report["stats"]
    print(f"Polarity monitor: {stats['tracked_pairs']} pairs, "
          f"{stats['total_observations']} observations, "
          f"{stats['total_flips']} flips.\n")
    flips = report["recent_flips"]
    if flips:
        print("Recent flips:")
        for f in flips[:10]:
            print(f"  - [{f['flipped_at'][:19]}] {f['note']}")
    vol = report["consensus_volatility"]
    if vol:
        print(f"\nMost volatile pairs (flip rate):")
        for pair, rate in sorted(vol.items(), key=lambda x: x[1], reverse=True)[:5]:
            print(f"  {pair}: {rate:.1%}")
    return 0


def _cmd_flag_survival(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    report = flag_survival_report(config)
    if "error" in report:
        print(report["error"])
        return 1
    signals = report["signals"]
    if not signals:
        print("No flag survival data yet.")
        return 0
    print("Flag survival precision (confirmed / total):\n")
    for s in signals:
        print(f"  {s['signal']:<28} precision {s['precision']:.0%}  "
              f"({s['confirmed']}/{s['total']})")
    return 0


def _iso_date(text: str):
    from datetime import date

    return date.fromisoformat(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paperpulse", description="Relevance-ranked, trust-scored arXiv digests."
    )
    parser.add_argument("-c", "--config", default=None, help="path to paperpulse.yaml")
    parser.add_argument(
        "--debug", action="store_true", help="show full tracebacks on error"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="write a starter config file")
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument(
        "--preset",
        choices=sorted(TOPIC_PACKS),
        default=None,
        help="skip the wizard and use a topic pack",
    )
    p_init.add_argument(
        "--seed-avoid",
        default=None,
        metavar="FILE",
        help="comma/newline-separated factor names to seed `avoid_topics` from",
    )
    p_init.set_defaults(func=_cmd_init)

    p_run = sub.add_parser("run", help="fetch, rank, score, and write the digest")
    p_run.add_argument("--user", default="default")
    p_run.add_argument("--top-n", type=int, default=None)
    p_run.add_argument("--source", default=None, help="arxiv | biorxiv | pubmed")
    p_run.add_argument("--categories", nargs="+", default=None)
    p_run.add_argument("--llm", action="store_true", help="use an LLM for summaries")
    p_run.add_argument(
        "--online", action="store_true", help="enable network trust checks"
    )
    p_run.add_argument(
        "--full-text",
        action="store_true",
        help="read each paper's PDF, not just the abstract (needs paperpulse[pdf])",
    )
    p_run.add_argument("--include-seen", action="store_true")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument(
        "--format",
        choices=["markdown", "json"],
        default="markdown",
        help="output format for stdout -- json for scripting/automation "
        "(same shape as GET /api/digest)",
    )
    p_run.add_argument(
        "--no-diff",
        action="store_true",
        help="skip the 'What changed this week' section (it re-runs the "
        "pipeline once more to diff against the last run)",
    )
    p_run.set_defaults(func=_cmd_run)

    p_fb = sub.add_parser("feedback", help="teach the ranker from paper ids")
    p_fb.add_argument("--user", default="default")
    p_fb.add_argument("--like", nargs="+", default=None, metavar="ID")
    p_fb.add_argument("--dislike", nargs="+", default=None, metavar="ID")
    p_fb.add_argument(
        "--reason",
        choices=["irrelevant", "crowded", "weak-result", "already-tried"],
        default=None,
        help="why the dislikes were disliked; crowded/weak-result/already-tried "
        "also log the topic to `topics_db`",
    )
    p_fb.set_defaults(func=_cmd_feedback)

    p_sim = sub.add_parser(
        "similar", help="find papers similar to your code / notebook"
    )
    p_sim.add_argument("path", help="path to a .py / .ipynb file")
    p_sim.add_argument("--top-n", type=int, default=10)
    p_sim.set_defaults(func=_cmd_similar)

    p_export = sub.add_parser(
        "export", help="today's digest as BibTeX (Zotero/Mendeley/LaTeX)"
    )
    p_export.add_argument("--top-n", type=int, default=None)
    p_export.add_argument("-o", "--output", default=None, metavar="FILE", help="write to a .bib file instead of stdout")
    p_export.add_argument("--quiet", action="store_true", help="hide progress")
    p_export.set_defaults(func=_cmd_export)

    p_note = sub.add_parser("note", help="add or list notes on a paper (needs community_db)")
    p_note.add_argument("paper_id")
    p_note.add_argument("text", nargs="?", default=None, help="omit to list existing notes")
    p_note.add_argument("--user", default="default")
    p_note.set_defaults(func=_cmd_note)

    p_factors = sub.add_parser(
        "factors", help="known/already-tried factor log (shared by A2 + D2)"
    )
    factors_sub = p_factors.add_subparsers(dest="factors_command", required=True)

    p_factors_add = factors_sub.add_parser("add", help="log a factor/topic")
    p_factors_add.add_argument("name")
    p_factors_add.add_argument("--aliases", default=None, help="comma-separated")
    p_factors_add.add_argument(
        "--source", choices=["manual", "literature"], default="manual"
    )
    p_factors_add.add_argument(
        "--result", choices=sorted({"dead", "weak", "promising", "untested"}), default="untested"
    )
    p_factors_add.add_argument("--region", default=None)
    p_factors_add.add_argument("--notes", default=None)
    p_factors_add.set_defaults(func=_cmd_factors_add)

    p_factors_list = factors_sub.add_parser("list", help="list logged factors/topics")
    p_factors_list.set_defaults(func=_cmd_factors_list)

    p_factors_check = factors_sub.add_parser(
        "check", help="run today's digest and report new evidence on tracked dead/weak factors (F2)"
    )
    p_factors_check.set_defaults(func=_cmd_factors_check)

    p_diff = sub.add_parser(
        "diff", help="what changed since the last run for this category set"
    )
    p_diff.add_argument(
        "--mark",
        action="store_true",
        help="update last_seen_at on reported factors (default: leave untouched, "
        "so repeating the diff shows the same answer)",
    )
    p_diff.set_defaults(func=_cmd_diff)

    p_score_acc = sub.add_parser(
        "score-accuracy",
        help="like-rate by trust badge -- is the trust score actually "
        "predictive of what you find useful?",
    )
    p_score_acc.add_argument("--user", default="default")
    p_score_acc.set_defaults(func=_cmd_score_accuracy)

    p_alpha = sub.add_parser(
        "alpha", help="today's papers as alpha cards (claim, data, effect sizes)"
    )
    p_alpha.add_argument("--top-n", type=int, default=None)
    p_alpha.add_argument(
        "--min-testability",
        type=int,
        choices=[1, 2, 3, 4],
        default=None,
        help="only show cards specifying at least this many of "
        "data/effect/universe/period",
    )
    p_alpha.add_argument(
        "--full-text",
        action="store_true",
        help="read each paper's PDF for richer cards (needs paperpulse[pdf])",
    )
    p_alpha.add_argument("--quiet", action="store_true", help="hide progress")
    p_alpha.set_defaults(func=_cmd_alpha)

    p_src = sub.add_parser("sources", help="list available paper sources")
    p_src.set_defaults(func=_cmd_sources)

    p_reconcile = sub.add_parser(
        "reconcile",
        help="run ground-truth reconcilers (retraction, replication, finance "
        "decay) against the validation ledger",
    )
    p_reconcile.set_defaults(func=_cmd_reconcile)

    p_calibration = sub.add_parser(
        "calibration",
        help="per-badge calibration report against realized outcomes "
        "(Brier score, lift over base rate)",
    )
    p_calibration.add_argument(
        "--outcome", default=None,
        help="filter to one outcome type (e.g. retracted, oos_decay)",
    )
    p_calibration.set_defaults(func=_cmd_calibration)

    p_polarity = sub.add_parser(
        "polarity",
        help="polarity-flip monitor: tracked contradiction pairs, flips, "
        "and consensus volatility",
    )
    p_polarity.set_defaults(func=_cmd_polarity)

    p_flag_survival = sub.add_parser(
        "flag-survival",
        help="community flag-survival precision report: which signals "
        "have the best realized precision against ground truth",
    )
    p_flag_survival.set_defaults(func=_cmd_flag_survival)

    p_ingest = sub.add_parser(
        "ingest", help="load arXiv papers into the Postgres warehouse (uses PG* env vars)"
    )
    p_ingest.add_argument("--area", action="append", help="area to load; repeatable (default: all)")
    p_ingest.add_argument("--days", type=int, default=4, help="days to look back (default: 4)")
    p_ingest.add_argument("--start", type=_iso_date, help="window start, YYYY-MM-DD (for backfills)")
    p_ingest.add_argument("--end", type=_iso_date, help="window end, YYYY-MM-DD (default: today)")
    p_ingest.add_argument("--max-results", type=int, default=3000, help="row limit per area")
    p_ingest.add_argument(
        "--from-file", metavar="XML", help="load a saved arXiv response instead of calling arXiv"
    )
    p_ingest.set_defaults(func=_cmd_ingest)

    p_digest = sub.add_parser("digest", help="write today's digest from the Postgres warehouse")
    p_digest.add_argument("--out", default="digests", help="folder to save to")
    p_digest.add_argument("--days", type=int, default=7, help="how far back to look")
    p_digest.add_argument("--per-area", type=int, default=10, help="most papers per area")
    p_digest.set_defaults(func=_cmd_digest)

    p_serve = sub.add_parser("serve", help="run the REST API + web dashboard")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def _friendly_error(exc: Exception) -> str | None:
    """Map known failure modes to a one-line human message; None = unknown."""
    import urllib.error

    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (429, 503):
            return (
                f"The paper source is rate-limiting us (HTTP {exc.code}) -- "
                "wait a minute and retry."
            )
        if exc.code in (403, 406):
            return (
                f"The paper source refused the request (HTTP {exc.code}). "
                "It may be blocking this network; retry later or from "
                "another connection."
            )
        return f"The paper source returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Network problem reaching the paper source: {exc.reason}"
    if isinstance(exc, TimeoutError):
        return "The paper source timed out -- check your connection and retry."
    if isinstance(exc, yaml.YAMLError):
        return f"paperpulse.yaml is not valid YAML: {exc}"
    return None


def main(argv: list[str] | None = None) -> int:
    # Digests carry emoji/unicode badges; a non-UTF-8 console codepage (the
    # Windows default) would otherwise crash on print() rather than showing them.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        if args.debug:
            raise
        message = _friendly_error(exc)
        if message is None:
            message = f"{type(exc).__name__}: {exc}"
        from rich.console import Console
        from rich.markup import escape

        Console(stderr=True).print(
            f"[red]Error:[/red] {escape(message)}\n[dim]Re-run with --debug for the full traceback.[/dim]"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
