from app.schema.database import DatabaseDesign


def table_summary(database: DatabaseDesign) -> str:
    """Table names, sizes and columns only, so prompts stay short."""
    return "\n".join(
        f"- {t.name} ({t.estimated_row_count}): {', '.join(c.name for c in t.columns)}"
        for t in database.tables
    )
