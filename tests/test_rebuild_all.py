import importlib.machinery
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("mesa_rebuild_all_script", str(ROOT / "rebuild-all"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
rebuild = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = rebuild
LOADER.exec_module(rebuild)
mesa = rebuild.mesa


class BuildOrderTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name) / "repo"
        (self.root / "images").mkdir(parents=True)
        (self.root / "mesa").write_text("")
        root_patch = patch.object(rebuild, "ROOT", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

    def raw_variant(self, name, content):
        directory = self.root / "images" / name
        directory.mkdir()
        path = directory / "Dockerfile"
        path.write_text(content)
        return path

    def variant(self, name, parent):
        return self.raw_variant(name, f"FROM {parent}\n")

    def test_current_variants_build_in_dependency_order(self):
        self.variant("security", "localhost/mesa:dev")
        self.variant("dev", "localhost/mesa:latest")
        self.variant("ide", "localhost/mesa:dev")
        self.assertEqual(rebuild.build_order(), ["base", "dev", "ide", "security"])

    def test_independent_variants_are_included(self):
        self.variant("dev", "localhost/mesa:latest")
        self.variant("custom", "localhost/mesa:base")
        self.variant("external", "docker.io/library/archlinux")
        self.assertEqual(
            rebuild.build_order(),
            ["base", "custom", "dev", "external"],
        )

    def test_missing_local_parent_is_rejected(self):
        self.variant("child", "localhost/mesa:missing")
        with self.assertRaisesRegex(RuntimeError, "missing local variant 'missing'"):
            rebuild.build_order()

    def test_dependency_cycle_is_rejected(self):
        self.variant("one", "localhost/mesa:two")
        self.variant("two", "localhost/mesa:one")
        with self.assertRaisesRegex(RuntimeError, "cycle"):
            rebuild.build_order()

    def test_from_platform_and_later_stages_are_included(self):
        self.variant("dev", "localhost/mesa:latest")
        self.variant(
            "aaa",
            "--platform=linux/amd64 localhost/mesa:dev AS build\n"
            "FROM docker.io/library/archlinux",
        )
        self.assertEqual(rebuild.build_order(), ["base", "dev", "aaa"])

    def test_local_parent_in_final_stage_is_included(self):
        self.variant("dev", "localhost/mesa:latest")
        self.variant(
            "aaa",
            "docker.io/library/archlinux AS build\nFROM localhost/mesa:dev",
        )
        self.assertEqual(rebuild.build_order(), ["base", "dev", "aaa"])

    def test_dynamic_from_reference_is_rejected(self):
        self.variant("child", "${BASE_IMAGE}")
        with self.assertRaisesRegex(RuntimeError, "dynamic FROM reference"):
            rebuild.build_order()

    def test_option_like_variant_name_is_rejected(self):
        self.variant("--no-cache", "docker.io/library/archlinux")
        with self.assertRaisesRegex(RuntimeError, "invalid variant name"):
            rebuild.build_order()

    def test_continued_from_lines_are_rejected(self):
        cases = (
            ("backslash", "FROM localhost/mesa:dev \\\n"),
            ("backtick", "FROM localhost/mesa:dev `\n"),
        )
        for name, content in cases:
            with self.subTest(name=name):
                path = self.raw_variant(name, content)
                with self.assertRaisesRegex(RuntimeError, "continued FROM line"):
                    rebuild.dockerfile_references(path)

    def test_escape_directive_is_rejected(self):
        path = self.raw_variant(
            "child",
            "# escape=`\nFROM --platform=linux/amd64 `\n localhost/mesa:dev\n",
        )
        with self.assertRaisesRegex(RuntimeError, "escape directives"):
            rebuild.dockerfile_references(path)

    def test_unsupported_from_option_is_rejected(self):
        self.variant("child", "--network=none localhost/mesa:dev")
        with self.assertRaisesRegex(RuntimeError, "unsupported FROM option"):
            rebuild.build_order()

    def test_base_variant_name_is_rejected(self):
        self.variant("base", "docker.io/library/archlinux")
        with self.assertRaisesRegex(RuntimeError, "reserved variant name"):
            rebuild.build_order()

    def test_latest_variant_name_is_rejected(self):
        self.variant("latest", "docker.io/library/archlinux")
        with self.assertRaisesRegex(RuntimeError, "reserved variant name"):
            rebuild.build_order()

    def test_build_images_invokes_mesa_in_order(self):
        with (
            patch.object(rebuild, "run_command") as run,
            redirect_stdout(io.StringIO()),
        ):
            rebuild.build_images(["base", "dev", "ide"])
        self.assertEqual(
            run.call_args_list,
            [
                call([str(self.root / "mesa"), "build", "base"]),
                call([str(self.root / "mesa"), "build", "dev"]),
                call([str(self.root / "mesa"), "build", "ide"]),
            ],
        )


class RepositoryInventoryTests(unittest.TestCase):
    def test_actual_repository_build_order(self):
        self.assertEqual(
            rebuild.build_order(), ["base", "dev", "ide", "security"]
        )


class ListEnvironmentsTests(unittest.TestCase):
    def test_ls_parsing_and_status_filter(self):
        output = """env-a\trunning\tlocalhost/mesa:dev\tgui
env-b\tstopped\tlocalhost/mesa:ide\tgui
env-c\tstopped\tlocalhost/mesa:dev\tgui
env-d\tstopped\tlocalhost/mesa:security\tgui
env-e\tstopped\tlocalhost/mesa:dev\tgui
env-f\tstopped\tlocalhost/mesa:dev\tgui
env-z\tdata only\tlocalhost/mesa:dev\tgui
"""
        with patch.object(
            rebuild, "capture_command", return_value=SimpleNamespace(stdout=output)
        ) as capture:
            environments = rebuild.list_environments()
        self.assertEqual(
            [(environment.name, environment.status) for environment in environments],
            [
                ("env-a", "running"),
                ("env-b", "stopped"),
                ("env-c", "stopped"),
                ("env-d", "stopped"),
                ("env-e", "stopped"),
                ("env-f", "stopped"),
            ],
        )
        capture.assert_called_once_with([str(ROOT / "mesa"), "ls"])

    def test_malformed_ls_output_is_rejected(self):
        with patch.object(
            rebuild, "capture_command", return_value=SimpleNamespace(stdout="not-tab-separated\n")
        ):
            with self.assertRaisesRegex(RuntimeError, "could not parse"):
                rebuild.list_environments()


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.data_dir = Path(self.tempdir.name) / "data"
        data_patch = patch.object(mesa, "DATA_DIR", self.data_dir)
        data_patch.start()
        self.addCleanup(data_patch.stop)

    def write_env(self, name, content):
        path = mesa.env_file(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def test_original_image_and_all_socket_flags_are_preserved(self):
        self.write_env(
            "env-b",
            "image=localhost/mesa:ide\nsockets=gui,audio,bus,ssh-agent\n",
        )
        target = rebuild.load_target(rebuild.Environment("env-b", "stopped"))
        self.assertEqual(target.image, "localhost/mesa:ide")
        self.assertEqual(target.sockets, frozenset({"gui", "audio", "bus", "ssh-agent"}))
        self.assertEqual(target.status, "stopped")

    def test_empty_socket_value_means_none_not_current_default(self):
        self.write_env("plain", "image=localhost/mesa:dev\nsockets=\n")
        with patch.object(mesa, "default_sockets", return_value={"gui"}) as sockets_mock:
            target = rebuild.load_target(rebuild.Environment("plain", "running"))
        self.assertEqual(target.sockets, frozenset())
        sockets_mock.assert_not_called()

    def test_missing_metadata_is_rejected(self):
        with self.assertRaisesRegex(rebuild.TargetError, "missing recorded image, sockets"):
            rebuild.load_target(rebuild.Environment("unknown", "stopped"))

    def test_unknown_socket_flag_is_rejected(self):
        self.write_env("bad", "image=localhost/mesa:dev\nsockets=gui,unknown\n")
        with self.assertRaisesRegex(rebuild.TargetError, "unknown recorded socket flags: unknown"):
            rebuild.load_target(rebuild.Environment("bad", "stopped"))

    def test_prepare_targets_skips_only_incomplete_environments(self):
        self.write_env("good", "image=localhost/mesa:dev\nsockets=gui\n")
        self.write_env("bad", "image=localhost/mesa:ide\n")
        targets, errors = rebuild.prepare_targets([
            rebuild.Environment("good", "running"),
            rebuild.Environment("bad", "stopped"),
        ])
        self.assertEqual([target.name for target in targets], ["good"])
        self.assertEqual(len(errors), 1)
        self.assertIn("bad: missing recorded sockets", errors[0])


class RecreateTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.data_dir = Path(self.tempdir.name) / "data"
        data_patch = patch.object(mesa, "DATA_DIR", self.data_dir)
        data_patch.start()
        self.addCleanup(data_patch.stop)

    def test_running_container_is_recreated_without_stop(self):
        target = rebuild.Target("env-a", "running", "localhost/mesa:dev", frozenset({"gui"}))
        with (
            patch.object(mesa, "create_container") as create,
            patch.object(mesa, "podman") as podman,
            patch.object(
                mesa, "podman_output", return_value="mesa-env-a\tUp 2 seconds\n"
            ) as status,
            redirect_stdout(io.StringIO()),
        ):
            rebuild.recreate_target(target)
        create.assert_called_once_with("env-a", "localhost/mesa:dev", {"gui"})
        podman.assert_not_called()
        status.assert_called_once_with(
            "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"
        )
        self.assertTrue(mesa.workspace_dir("env-a").is_dir())

    def test_stopped_container_is_returned_to_stopped_state(self):
        target = rebuild.Target(
            "env-b", "stopped", "localhost/mesa:ide", frozenset({"gui", "audio"})
        )
        with (
            patch.object(mesa, "create_container") as create,
            patch.object(mesa, "podman") as podman,
            patch.object(
                mesa,
                "podman_output",
                return_value="mesa-env-b\tExited (0) 2 seconds ago\n",
            ) as status,
            redirect_stdout(io.StringIO()),
        ):
            rebuild.recreate_target(target)
        create.assert_called_once_with(
            "env-b", "localhost/mesa:ide", {"gui", "audio"}
        )
        podman.assert_called_once_with("stop", "mesa-env-b")
        status.assert_called_once_with(
            "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"
        )

    def test_running_container_that_exits_is_a_failure(self):
        target = rebuild.Target("env-a", "running", "localhost/mesa:dev", frozenset())
        with (
            patch.object(mesa, "create_container"),
            patch.object(
                mesa,
                "podman_output",
                return_value="mesa-env-a\tExited (1) 1 second ago\n",
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "expected status running, found stopped"):
                rebuild.recreate_target(target)

    def test_stop_failure_reports_the_actual_replacement_status(self):
        target = rebuild.Target("env-b", "stopped", "localhost/mesa:ide", frozenset())
        with (
            patch.object(mesa, "create_container"),
            patch.object(
                mesa,
                "podman",
                side_effect=subprocess.CalledProcessError(1, ["podman", "stop"]),
            ),
            patch.object(
                mesa, "podman_output", return_value="mesa-env-b\tUp 1 second\n"
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "replacement is running"):
                rebuild.recreate_target(target)


    def test_missing_container_is_not_reported_as_stopped(self):
        target = rebuild.Target("env-b", "stopped", "localhost/mesa:ide", frozenset())
        with (
            patch.object(mesa, "create_container"),
            patch.object(mesa, "podman"),
            patch.object(mesa, "podman_output", return_value=""),
        ):
            with self.assertRaisesRegex(RuntimeError, "expected status stopped, found missing"):
                rebuild.recreate_target(target)

    def test_creation_failure_reports_the_current_container_status(self):
        target = rebuild.Target("env-a", "running", "localhost/mesa:dev", frozenset())
        with (
            patch.object(mesa, "create_container", side_effect=OSError("boom")),
            patch.object(mesa, "podman_output", return_value=""),
        ):
            with self.assertRaisesRegex(RuntimeError, "current container status is missing"):
                rebuild.recreate_target(target)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.running = rebuild.Target(
            "env-a", "running", "localhost/mesa:dev", frozenset({"gui"})
        )
        self.stopped = rebuild.Target(
            "env-b", "stopped", "localhost/mesa:ide", frozenset({"gui"})
        )

    def test_abort_prevents_build(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(rebuild, "prepare_targets", return_value=([self.running], [])),
            patch.object(mesa, "confirm", return_value=False),
            patch.object(rebuild, "build_images") as build,
            redirect_stdout(io.StringIO()),
        ):
            result = rebuild.main([])
        self.assertEqual(result, 1)
        build.assert_not_called()

    def test_abort_without_eligible_targets_prevents_build(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(rebuild, "prepare_targets", return_value=([], ["bad metadata"])),
            patch.object(mesa, "confirm", return_value=False) as confirm,
            patch.object(rebuild, "build_images") as build,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            result = rebuild.main([])
        self.assertEqual(result, 1)
        confirm.assert_called_once_with("Build all images?")
        build.assert_not_called()

    def test_build_failure_prevents_all_recreation(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base", "dev"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(rebuild, "prepare_targets", return_value=([self.running], [])),
            patch.object(
                rebuild,
                "build_images",
                side_effect=subprocess.CalledProcessError(7, ["podman"]),
            ),
            patch.object(rebuild, "recreate_target") as recreate,
            patch.object(mesa, "confirm") as confirm,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            result = rebuild.main(["--yes"])
        self.assertEqual(result, 7)
        recreate.assert_not_called()
        confirm.assert_not_called()

    def test_success_builds_then_recreates_every_target(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base", "dev"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(
                rebuild, "prepare_targets", return_value=([self.running, self.stopped], [])
            ),
            patch.object(rebuild, "build_images") as build,
            patch.object(rebuild, "recreate_target") as recreate,
            redirect_stdout(io.StringIO()),
        ):
            result = rebuild.main(["--yes"])
        self.assertEqual(result, 0)
        build.assert_called_once_with(["base", "dev"])
        self.assertEqual(recreate.call_args_list, [call(self.running), call(self.stopped)])

    def test_metadata_skips_cause_nonzero_after_other_work_finishes(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(rebuild, "prepare_targets", return_value=([self.running], ["bad metadata"])),
            patch.object(rebuild, "build_images") as build,
            patch.object(rebuild, "recreate_target") as recreate,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            result = rebuild.main(["--yes"])
        self.assertEqual(result, 1)
        build.assert_called_once()
        recreate.assert_called_once_with(self.running)

    def test_one_recreation_failure_does_not_stop_remaining_targets(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(
                rebuild, "prepare_targets", return_value=([self.running, self.stopped], [])
            ),
            patch.object(rebuild, "build_images"),
            patch.object(
                rebuild, "recreate_target", side_effect=[RuntimeError("boom"), None]
            ) as recreate,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            result = rebuild.main(["--yes"])
        self.assertEqual(result, 1)
        self.assertEqual(recreate.call_count, 2)

    def test_no_containers_still_builds_all_images(self):
        with (
            patch.object(rebuild, "build_order", return_value=["base", "dev"]),
            patch.object(rebuild, "list_environments", return_value=[]),
            patch.object(rebuild, "prepare_targets", return_value=([], [])),
            patch.object(rebuild, "build_images") as build,
            patch.object(rebuild, "recreate_target") as recreate,
            redirect_stdout(io.StringIO()),
        ):
            result = rebuild.main(["--yes"])
        self.assertEqual(result, 0)
        build.assert_called_once_with(["base", "dev"])
        recreate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
