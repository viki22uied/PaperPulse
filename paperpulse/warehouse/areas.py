"""Research areas the warehouse covers.

Each area is fetched on its own. arXiv publishes far more AI papers than
finance papers, so one shared query with a row limit would lose the small ones.
"""

AREAS: dict[str, list[str]] = {
    "ai_ml": ["cs.LG", "cs.AI", "cs.CL", "cs.CV", "cs.IR", "cs.NE", "stat.ML"],
    "math_stats": ["math.OC", "math.ST", "math.PR", "math.NA", "stat.ME", "stat.CO"],
    "finance": ["q-fin.*", "econ.EM"],
}
