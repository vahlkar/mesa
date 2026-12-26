import importlib.machinery
import importlib.util
import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("mesa_manager", str(ROOT / "mesa"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
mesa = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(mesa)


class RenderAgentInstructionsTests(unittest.TestCase):
    def test_image_layers_are_cumulative_and_specific(self):
        cases = (
            ("localhost/mesa:latest", "base", ("## Base image",), ("## Dev image", "## IDE image", "## Security image")),
            ("localhost/mesa:dev", "dev", ("## Base image", "## Dev image"), ("## IDE image", "## Security image")),
            ("localhost/mesa:ide", "ide", ("## Base image", "## Dev image", "## IDE image"), ("## Security image",)),
            ("localhost/mesa:security", "security", ("## Base image", "## Dev image", "## Security image"), ("## IDE image",)),
        )
        for image, variant, present, absent in cases:
            with self.subTest(image=image):
                text = mesa.render_agent_instructions(image)
                self.assertIn(f"# Mesa AI agent instructions — `{variant}` image", text)
                self.assertIn("## Environment", text)
                self.assertIn("## Persistent storage", text)
                for heading in present:
                    self.assertIn(heading, text)
                for heading in absent:
                    self.assertNotIn(heading, text)

    def test_base_aliases_render_identically(self):
        self.assertEqual(
            mesa.render_agent_instructions("localhost/mesa:latest"),
            mesa.render_agent_instructions("localhost/mesa:base"),
        )

    def test_dev_instructions_cover_mamba_and_persistent_paths(self):
        text = mesa.render_agent_instructions("localhost/mesa:dev")
        for expected in (
            "`micromamba` and `m`",
            "The `conda` command is **not** installed",
            "/home/researcher/bin",
            "/workspace",
            "/home/researcher/.vibe",
            "/home/researcher/.local/share/fish",
            "/home/researcher/.java/.userPrefs",
            "~/.local/share/mesa/<name>/workspace",
            "~/.local/share/mesa/<name>/vibe",
            "~/.local/share/mesa/<name>/fish",
            "~/.local/share/mesa/<name>/java-prefs",
            "$XDG_DATA_HOME/mesa/<name>/",
        ):
            self.assertIn(expected, text)

    def test_storage_table_covers_all_persistent_mounts(self):
        text = (ROOT / "agent-instructions" / "common.md").read_text()
        for directory, container_path in mesa.PERSISTENT_MOUNTS:
            with self.subTest(directory=directory):
                self.assertIn(container_path, text)
                self.assertIn(f"~/.local/share/mesa/<name>/{directory}", text)
        self.assertIn("`/workspace`", text)
        self.assertIn("~/.local/share/mesa/<name>/workspace", text)

    def test_unknown_image_does_not_claim_builtin_packages(self):
        text = mesa.render_agent_instructions("docker.io/library/archlinux")
        self.assertIn("unrecognized image", text)
        self.assertIn("No built-in package list is asserted", text)
        self.assertNotIn("micromamba", text)
        self.assertNotIn("## Persistent storage", text)

    def test_layer_map_matches_dockerfile_parents(self):
        def parent(layer):
            path = ROOT / "Dockerfile" if layer == "base" else ROOT / "images" / layer / "Dockerfile"
            match = re.search(r"^FROM\s+(\S+)", path.read_text(), re.M)
            self.assertIsNotNone(match)
            return match.group(1)

        for image, layers in mesa.AGENT_IMAGE_LAYERS.items():
            with self.subTest(image=image):
                chain = [layers[-1]]
                current = layers[-1]
                while current != "base":
                    parent_ref = parent(current)
                    self.assertTrue(parent_ref.startswith("localhost/mesa:"))
                    current = parent_ref.removeprefix("localhost/mesa:")
                    if current == "latest":
                        current = "base"
                    chain.append(current)
                self.assertEqual(tuple(reversed(chain)), layers)

    def test_explicit_dockerfile_packages_are_documented(self):
        for layer in ("base", "dev", "ide", "security"):
            with self.subTest(layer=layer):
                path = ROOT / "Dockerfile" if layer == "base" else ROOT / "images" / layer / "Dockerfile"
                match = re.search(
                    r"RUN pacman -Syu --noconfirm && pacman -S --noconfirm --needed \\\n(.*?)&& \\\n",
                    path.read_text(),
                    re.S,
                )
                self.assertIsNotNone(match)
                packages = match.group(1).replace("\\\n", " ").split()
                text = mesa.render_agent_instructions(f"localhost/mesa:{layer}")
                for package in packages:
                    self.assertRegex(text, rf"(?<![\w-]){re.escape(package)}(?![\w-])")


class InstallAgentInstructionsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.data_dir = Path(self.tempdir.name) / "data"
        self.path = self.data_dir / "env" / "vibe" / "AGENTS.md"

    def install(self, image):
        with patch.object(mesa, "DATA_DIR", self.data_dir), redirect_stderr(io.StringIO()):
            return mesa.install_agent_instructions("env", image)

    def test_update_preserves_user_content_and_is_idempotent(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("User before\n")
        self.assertTrue(self.install("localhost/mesa:dev"))
        first = self.path.read_text()
        self.assertTrue(first.startswith("User before\n\n"))

        self.path.write_text(first + "User after\n")
        self.assertTrue(self.install("localhost/mesa:ide"))
        updated = self.path.read_text()
        self.assertTrue(updated.startswith("User before\n\n"))
        self.assertTrue(updated.endswith("User after\n"))
        self.assertIn("## IDE image", updated)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_START), 1)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_END), 1)

        self.assertTrue(self.install("localhost/mesa:ide"))
        self.assertEqual(self.path.read_text(), updated)

    def test_unknown_image_replaces_stale_managed_instructions(self):
        self.assertTrue(self.install("localhost/mesa:dev"))
        self.assertTrue(self.install("docker.io/library/archlinux"))
        text = self.path.read_text()
        self.assertIn("unrecognized image", text)
        self.assertNotIn("micromamba", text)
        self.assertNotIn("## Base image", text)

    def test_missing_sources_leave_existing_file_untouched(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("Keep this file\n")
        with (
            patch.object(mesa, "ROOT", Path(self.tempdir.name) / "missing"),
            patch.object(mesa, "DATA_DIR", self.data_dir),
            redirect_stderr(io.StringIO()),
        ):
            self.assertFalse(mesa.install_agent_instructions("env", "localhost/mesa:dev"))
        self.assertEqual(self.path.read_text(), "Keep this file\n")

    def test_missing_sources_replace_stale_managed_block(self):
        self.assertTrue(self.install("localhost/mesa:dev"))
        with patch.object(mesa, "ROOT", Path(self.tempdir.name) / "missing"):
            self.assertTrue(self.install("localhost/mesa:ide"))
        text = self.path.read_text()
        self.assertIn("`ide` image (unavailable)", text)
        self.assertNotIn("micromamba", text)
        self.assertNotIn("## Base image", text)

    def test_missing_sources_replace_unknown_image_notice(self):
        self.assertTrue(self.install("docker.io/library/archlinux"))
        with patch.object(mesa, "ROOT", Path(self.tempdir.name) / "missing"):
            self.assertTrue(self.install("localhost/mesa:security"))
        text = self.path.read_text()
        self.assertIn("`security` image (unavailable)", text)
        self.assertNotIn("unrecognized image", text)

    def test_malformed_markers_are_never_modified(self):
        start = mesa.AGENT_INSTRUCTIONS_START.encode()
        end = mesa.AGENT_INSTRUCTIONS_END.encode()
        cases = (
            start + b"\nUser text\n",
            b"User text\n" + end + b"\n",
            start + b"\n" + start + b"\n" + end,
            end + b"\n" + start,
            b"```md\n" + start + b"\n```\n",
        )
        for content in cases:
            with self.subTest(content=content):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes(content)
                self.assertFalse(self.install("localhost/mesa:dev"))
                self.assertEqual(self.path.read_bytes(), content)
                self.assertFalse(self.install("localhost/mesa:dev"))
                self.assertEqual(self.path.read_bytes(), content)

    def test_crlf_and_surrounding_bytes_are_preserved(self):
        start = mesa.AGENT_INSTRUCTIONS_START.encode()
        end = mesa.AGENT_INSTRUCTIONS_END.encode()
        prefix = b"User before  \r\n\r\n"
        suffix = b"\r\nUser after  "
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(prefix + start + b"\r\nold instructions\r\n" + end + suffix)

        self.assertTrue(self.install("localhost/mesa:dev"))
        updated = self.path.read_bytes()
        self.assertTrue(updated.startswith(prefix))
        self.assertTrue(updated.endswith(suffix))
        self.assertIn(b"\r\n", updated)
        self.assertTrue(self.install("localhost/mesa:dev"))
        self.assertEqual(self.path.read_bytes(), updated)

    def test_symlink_target_is_rejected(self):
        outside = Path(self.tempdir.name) / "outside"
        outside.write_bytes(b"do not change")
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(outside)

        self.assertFalse(self.install("localhost/mesa:dev"))
        self.assertEqual(outside.read_bytes(), b"do not change")
        self.assertTrue(self.path.is_symlink())

    def test_update_errors_are_contained(self):
        with patch.object(mesa, "update_agent_instructions", side_effect=OSError("read-only")):
            self.assertFalse(self.install("localhost/mesa:dev"))

    def test_container_creation_continues_after_instruction_failure(self):
        with (
            patch.object(mesa, "image_exists", return_value=True),
            patch.object(mesa, "install_agent_instructions", return_value=False) as install,
            patch.object(mesa, "podman") as podman,
            patch.object(mesa, "DATA_DIR", self.data_dir),
            patch.object(mesa, "workspace_dir", return_value=Path(self.tempdir.name) / "workspace"),
        ):
            mesa.create_container("env", "localhost/mesa:base", set())

        install.assert_called_once_with("env", "localhost/mesa:base")
        podman.assert_called_once()
        self.assertEqual(podman.call_args.args[-1], "localhost/mesa:base")


if __name__ == "__main__":
    unittest.main()
