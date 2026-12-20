"""Explain the coverage of imported GitLab data on analytical pages."""
import streamlit as st


def gitlab_metric(result, field, value):
    """Show an unavailable metric distinctly from a measured zero."""
    coverage = result.get("gitlab_coverage") or {}
    total = coverage.get("total_mrs", 0)
    if field == "review":
        missing = coverage.get("missing_reviews", 0)
    elif field == "overlap":
        missing = coverage.get("missing_files", 0)
    else:
        return value
    return "—" if total and missing == total else value


def render_gitlab_notice(dataset, result=None):
    info = dataset.get("gitlab_import")
    if not isinstance(info, dict):
        return
    st.caption(
        "GitLab import: review timing is estimated from the first visible non-system "
        "comment by another account, not formal approval. A missing comment does "
        "not prove that no review happened. Actor types are unknown. Dependencies "
        "are inferred only from references in the imported project."
    )
    selection = info.get("selection")
    if isinstance(selection, dict):
        start, end = selection.get("updated_after"), selection.get("updated_before")
        if start and end:
            st.caption(
                f"Import scope (UTC): MRs updated {start[:10]} – {end[:10]}, plus all currently open MRs. "
                "Metrics and dependencies use only imported MRs; links to excluded MRs may be unresolved."
            )
        else:
            st.caption("Import scope: entire project history.")
    coverage = (result or {}).get("gitlab_coverage") or {}
    total = coverage.get("total_mrs", 0)
    if coverage.get("missing_discussions"):
        st.warning(
            f"Discussions are unavailable for {coverage['missing_discussions']} of {total} MRs. "
            "Dependencies and blockers include only available evidence. "
            "MRs without discussion access are excluded from review waiting counts. "
            "Import again with a read_api token for more complete results."
        )
    if coverage.get("incomplete_files") or coverage.get("missing_completion"):
        st.caption(
            "File overlaps include only available file paths and known lifetimes. "
            f"Incomplete file lists: {coverage.get('incomplete_files', 0)}; "
            f"unknown completion dates: {coverage.get('missing_completion', 0)}. "
            "Historical overlaps may be missing."
        )
    warnings = info.get("warnings") or []
    if warnings:
        st.warning(f"GitLab returned limited metadata for this import ({len(warnings)} notices).")
        with st.expander("Import notices"):
            st.text("\n".join(str(warning) for warning in warnings))
