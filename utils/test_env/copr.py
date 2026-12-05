"""
Test environment from a copr build.
"""

from __future__ import annotations

import functools
import logging
import os
import subprocess
from pathlib import Path

from ._base import TestEnv

TYPE_CHECKING = False
if TYPE_CHECKING:
    import copr.v3

logger = logging.getLogger("tmt_plans.utils.test_env.koji")


class CoprTestEnv(TestEnv):
    """
    Test environment from a copr build.
    """

    # TODO: Currently a packit job is assumed
    build_id: int
    """The copr build being tested."""
    chroot: str
    """The build chroot we are trying to get."""
    client: copr.v3.Client
    """Copr client session."""

    # TODO(python3.12): Add typing.override
    @classmethod
    def is_valid_env(cls) -> bool:  # noqa: D102
        return bool(
            os.environ.get("PACKIT_COPR_BUILD_ID") or os.environ.get("COPR_BUILD_ID"),
        )

    def __init__(self) -> None:
        from copr.v3 import Client

        self.build_id = int(
            os.environ.get("PACKIT_COPR_BUILD_ID") or os.environ["COPR_BUILD_ID"],
        )
        self.chroot = os.environ.get(
            "PACKIT_COPR_CHROOT",
            "fedora-rawhide-x86_64",
        )
        self.client = Client.create_from_config_file()

    # TODO(python3.12): Add typing.override
    @property
    def git_dir(self) -> Path:  # noqa: D102
        return self.packit_git_dir

    @functools.cached_property
    def packit_git_dir(self) -> Path:
        """
        Download the git from the packit folder.
        """
        # TODO: This would not be a dist-git, what name to give?
        if dist_git_path_env := os.environ.get("DIST_GIT_PATH"):
            return Path(dist_git_path_env)

        try:
            url = os.environ["PACKIT_TARGET_URL"]
            ref = os.environ["PACKIT_TARGET_SHA"]
        except KeyError as err:
            logger.error("Did not find expected packit environment variables!")
            raise SystemExit(2) from err
        dist_git_path = self.workdir / "dist-git"
        subprocess.run(
            ["git", "clone", url, dist_git_path],
            check=True,
        )
        subprocess.run(
            ["git", "checkout", "-d", ref],
            cwd=dist_git_path,
            check=True,
        )
        # TODO: navigate to the actual `specfile_path` of the requested project
        self.save_env("DIST_GIT_PATH", dist_git_path)
        return dist_git_path

    # TODO(python3.12): Add typing.override
    def get_rpms(self) -> None:  # noqa: D102
        import requests

        urls = self.client.build_chroot_proxy.get_results_urls(
            self.build_id,
            self.chroot,
        )
        for url in urls:
            name = url.rsplit("/", 1)[-1]
            dst = self.workdir / name

            logger.info("Downloading: %s/%s", self.workdir, name)
            response = requests.get(url)
            response.raise_for_status()
            dst.write_bytes(response.content)
