"""The nve section of the workspace CLAUDE.md: written, updated in place, user text kept."""
from nve import workspace_rules as wr


def test_new_workspace_gets_the_rules(tmp_path):
    assert wr.write(tmp_path)
    text = (tmp_path / "CLAUDE.md").read_text()
    assert wr.BEGIN in text and wr.END in text and "Never create or edit a skill here" in text
    assert not wr.write(tmp_path)   # idempotent


def test_old_header_is_replaced_and_user_text_kept(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("\n".join([
        "# nve workspace", "",
        "This folder is an nve-studio workspace. To edit a video, use the `/nve` skill. Talk to me in Vietnamese.",
        "Projects live in `projects/`, my own templates/scripts in `custom/`. Never modify the nve install folder.",
        "", "My brand colour is #B3121B."]) + "\n")
    wr.write(tmp_path)
    text = (tmp_path / "CLAUDE.md").read_text()
    assert text.count("# nve workspace") == 1 and "Talk to me in Vietnamese" not in text
    assert text.rstrip().endswith("My brand colour is #B3121B.")


def test_managed_section_is_updated_in_place(tmp_path):
    p = tmp_path / "CLAUDE.md"
    p.write_text(f"Intro by me.\n\n{wr.BEGIN}\nold rules\n{wr.END}\n\nOutro by me.\n")
    assert wr.write(tmp_path)
    text = p.read_text()
    assert text.startswith("Intro by me.") and text.rstrip().endswith("Outro by me.")
    assert "old rules" not in text and text.count(wr.BEGIN) == 1
