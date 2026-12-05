"""
Test environment from a koji (scratch) build.
"""

from __future__ import annotations

import functools
import logging
import os
import re
import subprocess
from pathlib import Path

from ._base import TestEnv

logger = logging.getLogger("tmt_plans.utils.test_env.koji")


class KojiTestEnv(TestEnv):
    """
    Test environment from a koji (scratch) build.
    """

    task_id: str
    """The koji taskID being tested."""

    # TODO(python3.12): Add typing.override
    @classmethod
    def is_valid_env(cls) -> bool:  # noqa: D102
        return bool(os.environ.get("KOJI_TASK_ID"))

    def __init__(self) -> None:
        self.task_id = os.environ["KOJI_TASK_ID"]

    @functools.cache
    def get_task_info(self) -> str:
        """
        Get the ``koji taskinfo``.
        """
        # TODO: Maybe we can parse this better
        result = subprocess.run(
            [
                "koji",
                "taskinfo",
                "-v",
                self.task_id,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        task_info = result.stdout
        task_error = result.stderr
        logger.info("Task info output:\n%s\nTask error:\n%s", task_info, task_error)
        return task_info

    @functools.cached_property
    def dist_git_path(self) -> Path:
        """
        Dist-git path from src.fedoraproject.org.
        """
        if dist_git_path_env := os.environ.get("DIST_GIT_PATH"):
            return Path(dist_git_path_env)

        source_match_obj = re.search(r"Source:\s*(.*)", self.get_task_info())
        if source_match_obj is None:
            logger.error(
                "Could not find 'Source:' in koji taskinfo output. Maybe a 500 error? "
                "Please retry.",
            )
            raise SystemExit(1)
        source = source_match_obj.group(1)
        source_match = re.search(r"git\+(?P<url>.*)#(?P<ref>.*)", source)
        assert source_match is not None
        repo_url = source_match.group("url")
        repo_ref = source_match.group("ref")

        # Clone the dist-git used in the build
        dist_git_path = self.workdir / "dist-git"
        subprocess.run(
            ["git", "clone", repo_url, dist_git_path],
            check=True,
        )
        subprocess.run(
            ["git", "checkout", "-d", repo_ref],
            cwd=dist_git_path,
            check=True,
        )
        self.save_env("DIST_GIT_PATH", dist_git_path)
        return dist_git_path

    # TODO(python3.12): Add typing.override
    def get_rpms(self) -> None:  # noqa: D102
        subprocess.run(
            ["koji", "download-task", self.task_id],
            cwd=self.workdir,
            check=True,
        )

    # TODO(python3.12): Add typing.override
    @property
    def git_dir(self) -> Path:  # noqa: D102
        return self.dist_git_path
