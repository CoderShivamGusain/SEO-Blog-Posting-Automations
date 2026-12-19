from main import run_menu


class EmptyWorkflow:
    def list_active_clients(self):
        return []


def run_with_inputs(inputs):
    answers = iter(inputs)
    output = []
    calls = {"sync": 0, "blogs": 0, "publish": 0, "layout": 0}

    def sync():
        calls["sync"] += 1
        return "sync done"

    def factory(name):
        def build():
            calls[name] += 1
            return EmptyWorkflow()
        return build

    run_menu(
        sync_clients=sync,
        blog_workflow_factory=factory("blogs"),
        publishing_workflow_factory=factory("publish"),
        layout_workflow_factory=factory("layout"),
        input_fn=lambda _prompt="": next(answers),
        output_fn=output.append,
    )
    return calls, "\n".join(output)


def test_menu_has_five_options_without_proposals():
    calls, text = run_with_inputs(["5"])
    assert "1. Sync clients" in text
    assert "2. Generate complete blogs with Groq" in text
    assert "3. Publish approved blogs to selected sites" in text
    assert "4. Refresh monthly sheet layout only" in text
    assert "5. Exit" in text
    assert "proposal" not in text.casefold()
    assert "6." not in text
    assert calls == {"sync": 0, "blogs": 0, "publish": 0, "layout": 0}


def test_each_option_runs_its_workflow():
    calls, _ = run_with_inputs(["1", "2", "3", "4", "5"])
    assert calls == {"sync": 1, "blogs": 1, "publish": 1, "layout": 1}


def test_old_option_six_is_invalid():
    calls, text = run_with_inputs(["6", "5"])
    assert "Invalid option. Enter 1, 2, 3, 4, or 5." in text
    assert calls == {"sync": 0, "blogs": 0, "publish": 0, "layout": 0}
