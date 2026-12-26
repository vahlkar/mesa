import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("mesa_manager_tmpfs", str(ROOT / "mesa"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
mesa = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(mesa)
ENTRYPOINT = ROOT / "mesa-entrypoint.sh"


class ContainerTmpfsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.data_dir = Path(self.tempdir.name) / "data"

    def create_args(self, image, sockets):
        with (
            patch.object(mesa, "image_exists", return_value=True),
            patch.object(mesa, "install_agent_instructions", return_value=True),
            patch.object(mesa, "podman") as podman,
            patch.object(mesa, "DATA_DIR", self.data_dir),
            patch.object(mesa, "workspace_dir", return_value=Path(self.tempdir.name) / "workspace"),
            patch.object(mesa, "wayland_socket_args", return_value=[]),
        ):
            mesa.create_container("env", image, sockets)
        return podman.call_args.args

    def test_every_builtin_image_gets_tmpfs_tmp(self):
        for image in mesa.BUILTIN_IMAGES:
            with self.subTest(image=image):
                args = self.create_args(image, set())
                self.assertIn(mesa.TMP_TMPFS_ARG, args)
                self.assertIn(f"--tmpfs=/run/user/{mesa.HOST_UID}:U,mode=0700", args)

    def test_builtin_gui_bind_is_outside_tmpfs(self):
        args = self.create_args("localhost/mesa:dev", {"gui"})
        bind = f"/tmp/.X11-unix:{mesa.X11_SOCKET_DIR}:Z"
        self.assertIn(mesa.TMP_TMPFS_ARG, args)
        self.assertIn(f"MESA_X11_SOCKET_DIR={mesa.X11_SOCKET_DIR}", args)
        self.assertIn(bind, args)
        self.assertNotIn("/tmp/.X11-unix:/tmp/.X11-unix:Z", args)
        self.assertFalse(mesa.X11_SOCKET_DIR.startswith("/tmp/"))
        self.assertFalse(mesa.X11_SOCKET_DIR.startswith(f"/run/user/{mesa.HOST_UID}/"))

    def test_custom_image_keeps_previous_behavior(self):
        args = self.create_args("docker.io/library/archlinux", {"gui"})
        self.assertNotIn(mesa.TMP_TMPFS_ARG, args)
        self.assertIn("/tmp/.X11-unix:/tmp/.X11-unix:Z", args)
        self.assertNotIn(f"/tmp/.X11-unix:{mesa.X11_SOCKET_DIR}:Z", args)
        self.assertFalse(any(arg.startswith("MESA_X11_SOCKET_DIR=") for arg in args))

    def test_every_container_has_a_signal_forwarding_init(self):
        for image in (*sorted(mesa.BUILTIN_IMAGES), "docker.io/library/archlinux"):
            with self.subTest(image=image):
                args = self.create_args(image, set())
                self.assertIn("--init", args)

    def test_base_image_installs_entrypoint(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("COPY mesa-entrypoint.sh /usr/local/bin/mesa-entrypoint", dockerfile)
        self.assertIn("RUN chmod 0755 /usr/local/bin/mesa-entrypoint", dockerfile)
        self.assertIn('ENTRYPOINT ["/usr/local/bin/mesa-entrypoint"]', dockerfile)


class EntrypointTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        root = Path(self.tempdir.name)
        self.link = root / "tmp" / ".X11-unix"
        self.target = root / "home" / "researcher" / ".mesa" / "x11"
        self.link.parent.mkdir(parents=True)
        self.target.mkdir(parents=True)

    def run_entrypoint(self, *command, with_socket=True):
        env = os.environ.copy()
        env["MESA_X11_LINK"] = str(self.link)
        if with_socket:
            env["MESA_X11_SOCKET_DIR"] = str(self.target)
        else:
            env.pop("MESA_X11_SOCKET_DIR", None)
        return subprocess.run(
            ["/bin/sh", str(ENTRYPOINT), *command],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_shell_syntax(self):
        subprocess.run(["/bin/sh", "-n", str(ENTRYPOINT)], check=True)

    def test_creates_link_execs_command_and_is_idempotent(self):
        for _ in range(2):
            result = self.run_entrypoint("/usr/bin/readlink", str(self.link))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(self.target))
            self.assertTrue(self.link.is_symlink())
            self.assertEqual(os.readlink(self.link), str(self.target))

    def test_no_socket_directory_skips_link(self):
        result = self.run_entrypoint("/bin/true", with_socket=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.link.exists())
        self.assertFalse(self.link.is_symlink())

    def test_existing_directory_is_rejected(self):
        self.link.mkdir()
        result = self.run_entrypoint("/bin/true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a symlink", result.stderr)
        self.assertTrue(self.link.is_dir())
        self.assertFalse(self.link.is_symlink())

    def test_wrong_symlink_is_rejected(self):
        wrong_target = Path(self.tempdir.name) / "wrong"
        self.link.symlink_to(wrong_target)
        result = self.run_entrypoint("/bin/true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected target", result.stderr)
        self.assertEqual(os.readlink(self.link), str(wrong_target))


if __name__ == "__main__":
    unittest.main()
