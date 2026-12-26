import importlib.machinery
import importlib.util
import io
import os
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


class ExternalAgentPathTests(unittest.TestCase):
    def test_default_source_respects_vibe_home(self):
        home = Path("/tmp/custom-vibe-home")
        with patch.dict(os.environ, {"VIBE_HOME": str(home)}, clear=True):
            self.assertEqual(mesa.external_agents_path(), home / "AGENTS.md")

    def test_explicit_source_overrides_vibe_home(self):
        source = Path("/tmp/dotfiles/agents/AGENTS.md")
        with patch.dict(
            os.environ,
            {
                "VIBE_HOME": "/tmp/ignored-vibe-home",
                mesa.EXTERNAL_AGENTS_FILE_ENV: str(source),
            },
            clear=True,
        ):
            self.assertEqual(mesa.external_agents_path(), source)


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
        self.external_path = Path(self.tempdir.name) / "host-vibe" / "AGENTS.md"

    def install(self, image, external_path=None):
        source = self.external_path if external_path is None else external_path
        with (
            patch.object(mesa, "DATA_DIR", self.data_dir),
            patch.object(mesa, "external_agents_path", return_value=source),
            redirect_stderr(io.StringIO()),
        ):
            return mesa.install_agent_instructions("env", image)

    def write_external(self, content):
        self.external_path.parent.mkdir(parents=True, exist_ok=True)
        self.external_path.write_text(content)

    def test_external_instructions_are_merged_refreshed_and_idempotent(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("Destination before\n")
        self.write_external("External version one\n")

        self.assertTrue(self.install("localhost/mesa:dev"))
        first = self.path.read_text()
        self.assertTrue(first.startswith("Destination before\n\n"))
        self.assertEqual(first.count("External version one"), 1)
        self.assertLess(first.index("External version one"), first.index("# Mesa AI"))

        self.path.write_text(first + "Destination after\n")
        self.write_external("External version two\n")
        self.assertTrue(self.install("localhost/mesa:ide"))
        updated = self.path.read_text()
        self.assertTrue(updated.startswith("Destination before\n\n"))
        self.assertTrue(updated.endswith("Destination after\n"))
        self.assertNotIn("External version one", updated)
        self.assertEqual(updated.count("External version two"), 1)
        self.assertIn("## IDE image", updated)
        self.assertNotIn("# Mesa AI agent instructions — `dev` image", updated)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_START), 1)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_END), 1)

        self.assertTrue(self.install("localhost/mesa:ide"))
        self.assertEqual(self.path.read_text(), updated)

    def test_removed_external_file_is_removed_from_managed_block(self):
        self.write_external("Temporary personal instructions\n")
        self.assertTrue(self.install("localhost/mesa:dev"))
        self.assertIn("Temporary personal instructions", self.path.read_text())

        self.external_path.unlink()
        self.assertTrue(self.install("localhost/mesa:dev"))
        self.assertNotIn("Temporary personal instructions", self.path.read_text())

    def test_external_symlink_is_followed_without_modifying_target(self):
        target = Path(self.tempdir.name) / "dotfiles-AGENTS.md"
        target.write_text("Dotfiles personal instructions\n")
        original = target.read_bytes()
        self.external_path.parent.mkdir(parents=True)
        self.external_path.symlink_to(target)

        self.assertTrue(self.install("localhost/mesa:base"))
        self.assertIn("Dotfiles personal instructions", self.path.read_text())
        self.assertEqual(target.read_bytes(), original)
        self.assertTrue(self.external_path.is_symlink())

    def test_non_regular_external_file_leaves_destination_untouched(self):
        self.assertTrue(self.install("localhost/mesa:dev"))
        before = self.path.read_bytes()
        self.external_path.mkdir(parents=True)

        self.assertFalse(self.install("localhost/mesa:ide"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_external_mesa_block_is_replaced_rather_than_nested(self):
        self.write_external(
            f"Personal instructions\n{mesa.AGENT_INSTRUCTIONS_START}\n"
            f"Stale Mesa instructions\n{mesa.AGENT_INSTRUCTIONS_END}\n"
        )

        self.assertTrue(self.install("localhost/mesa:dev"))
        updated = self.path.read_text()
        self.assertIn("Personal instructions", updated)
        self.assertNotIn("Stale Mesa instructions", updated)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_START), 1)
        self.assertEqual(updated.count(mesa.AGENT_INSTRUCTIONS_END), 1)

    def test_malformed_external_file_leaves_destination_untouched(self):
        self.assertTrue(self.install("localhost/mesa:dev"))
        before = self.path.read_bytes()
        self.write_external(f"{mesa.AGENT_INSTRUCTIONS_START}\nUnterminated\n")

        self.assertFalse(self.install("localhost/mesa:ide"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_normalization_cannot_expose_external_markers(self):
        start = mesa.AGENT_INSTRUCTIONS_START.encode()
        end = mesa.AGENT_INSTRUCTIONS_END.encode()
        cases = (
            b"  " + start + b"  \r\n",
            b"  " + start + b"\r\nOld block\r\n" + end + b"  ",
        )
        self.path.parent.mkdir(parents=True)
        self.external_path.parent.mkdir(parents=True)
        for content in cases:
            with self.subTest(content=content):
                self.path.write_bytes(b"User\n")
                self.external_path.write_bytes(content)
                self.assertFalse(self.install("localhost/mesa:dev"))
                self.assertEqual(self.path.read_bytes(), b"User\n")

    def test_source_same_as_destination_is_rejected_without_modification(self):
        start = mesa.AGENT_INSTRUCTIONS_START.encode()
        end = mesa.AGENT_INSTRUCTIONS_END.encode()
        cases = (
            b"Personal instructions\n",
            start + b"\nPERSONAL EXTERNAL INSTRUCTIONS\n" + end + b"\n",
        )
        self.path.parent.mkdir(parents=True)
        for content in cases:
            with self.subTest(content=content):
                self.path.write_bytes(content)
                self.assertFalse(
                    self.install("localhost/mesa:dev", external_path=self.path)
                )
                self.assertEqual(self.path.read_bytes(), content)

    def test_hardlinked_source_and_destination_are_rejected(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("Personal instructions\n")
        self.external_path.parent.mkdir(parents=True)
        os.link(self.path, self.external_path)
        before = self.path.read_bytes()

        self.assertFalse(self.install("localhost/mesa:dev"))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.external_path.read_bytes(), before)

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

    def test_external_path_expansion_errors_are_contained(self):
        with (
            patch.object(mesa, "DATA_DIR", self.data_dir),
            patch.dict(os.environ, {mesa.EXTERNAL_AGENTS_FILE_ENV: "~/AGENTS.md"}),
            patch.object(Path, "expanduser", side_effect=RuntimeError("unresolvable home")),
            redirect_stderr(io.StringIO()),
        ):
            self.assertFalse(mesa.install_agent_instructions("env", "localhost/mesa:dev"))
        self.assertFalse(self.path.exists())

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
