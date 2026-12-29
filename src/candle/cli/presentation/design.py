"""A design review contains controlled messages and task identifiers only."""

from ...core.design import Review


def design_summary(review: Review) -> str:
    lines = [f"{review.status}  {review.experiment}  (static design review)"]
    for item in review.findings:
        where = "/".join(part for part in (item.task, item.arm) if part)
        lines.append(f"  {item.status}  {item.code}  {where}  {item.message}")
    lines.append("Plan, runtime coverage and independent acceptance checks still apply.")
    return "\n".join(lines)
