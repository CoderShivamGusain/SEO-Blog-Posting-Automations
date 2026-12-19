from __future__ import annotations

from config.settings import Settings, SettingsError
from services.client_sync_service import build_client_sync_service
from services.client_selection import select_clients
from services.blog_generation_service import build_blog_generation_workflow
from services.blog_publishing_service import build_blog_publishing_workflow
from services.sheet_layout_service import build_sheet_layout_service
from utils.logging_config import configure_logging


def run_menu(sync_clients=None, blog_workflow_factory=None, publishing_workflow_factory=None, layout_workflow_factory=None, input_fn=input, output_fn=print) -> None:
    # Keyword proposals are no longer a menu option: the Claude scheduler
    # (routine "SE-rank-blog-topic-gen") appends them to each client's monthly tab.
    while True:
        output_fn("\nSEO Blog Posting Automation\n")
        output_fn("1. Sync clients")
        output_fn("2. Generate complete blogs with Groq")
        output_fn("3. Publish approved blogs to selected sites")
        output_fn("4. Refresh monthly sheet layout only")
        output_fn("5. Exit")
        choice = input_fn("Select an option: ").strip()
        if choice == "1":
            try:
                if sync_clients is None:
                    settings = Settings.load()
                    settings.validate_for_sync()
                    service = build_client_sync_service(settings)
                    summary = service.sync_clients()
                else:
                    summary = sync_clients()
                output_fn(str(summary))
            except (SettingsError, ValueError, RuntimeError) as exc:
                output_fn(f"Sync clients failed: {exc}")
        elif choice == "2":
            try:
                if blog_workflow_factory is None:
                    settings = Settings.load()
                    settings.validate_for_blogs()
                    workflow = build_blog_generation_workflow(settings)
                else:
                    workflow = blog_workflow_factory()
                selected = select_clients(workflow.list_active_clients(), input_fn=input_fn, output_fn=output_fn)
                if selected:
                    output_fn(str(workflow.run(selected)))
            except (SettingsError, ValueError, RuntimeError) as exc:
                output_fn(f"Complete-blog run failed: {exc}")
        elif choice == "3":
            try:
                if publishing_workflow_factory is None:
                    settings = Settings.load(); settings.validate_for_publishing()
                    workflow = build_blog_publishing_workflow(settings)
                else:
                    workflow = publishing_workflow_factory()
                selected = select_clients(workflow.list_active_clients(), input_fn=input_fn, output_fn=output_fn)
                if selected:
                    preview = workflow.preview_eligible_rows(selected)
                    output_fn("\nSelected rows ready to publish:")
                    totals = {"blogger": 0, "dev.to": 0, "tumblr": 0, "substack": 0}
                    for client_name, counts, error in preview:
                        for site in totals: totals[site] += counts[site]
                        row_total = sum(counts.values())
                        output_fn(f"{client_name}: {row_total} rows -> Blogger {counts['blogger']} | Dev.to {counts['dev.to']} | Tumblr {counts['tumblr']} | Substack {counts['substack']}" + (f" ({error})" if error else ""))
                    output_fn(f"Total: Blogger {totals['blogger']} | Dev.to {totals['dev.to']} | Tumblr {totals['tumblr']} | Substack {totals['substack']}")
                    if any(totals.values()):
                        if workflow.confirm_publishing_accounts(selected, input_fn=input_fn, output_fn=output_fn):
                            mode = workflow.choose_mode(input_fn=input_fn, output_fn=output_fn)
                            if mode:
                                output_fn(str(workflow.run(selected, mode, input_fn=input_fn, output_fn=output_fn)))
                    else:
                        output_fn("No selected client has a publish-ready row.")
            except (SettingsError, ValueError, RuntimeError) as exc:
                output_fn(f"Blog posting run failed: {exc}")
        elif choice == "4":
            try:
                if layout_workflow_factory is None:
                    settings = Settings.load()
                    settings.validate_for_sheet_layout()
                    workflow = build_sheet_layout_service(settings)
                else:
                    workflow = layout_workflow_factory()
                selected = select_clients(workflow.list_active_clients(), input_fn=input_fn, output_fn=output_fn)
                if selected:
                    output_fn(str(workflow.run(selected)))
            except (SettingsError, ValueError, RuntimeError) as exc:
                output_fn(f"Sheet layout refresh failed: {exc}")
        elif choice == "5":
            output_fn("Goodbye.")
            return
        else:
            output_fn("Invalid option. Enter 1, 2, 3, 4, or 5.")


def main() -> None:
    configure_logging()
    run_menu()


if __name__ == "__main__":
    main()
