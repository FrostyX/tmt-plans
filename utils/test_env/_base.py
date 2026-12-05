"""
Main definition of the test environment navigation helper.
"""

from __future__ import annotations

import abc
import functools
import logging
import os
import sys
import tempfile
from pathlib import Path

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Any, ClassVar

    from ..results import Results, TmtResult

# TODO: Make this more configurable
logging.basicConfig(level="INFO")
logger = logging.getLogger("tmt_plans.utils.test_env")

CI_CONFIG_FILES = [
    "fedora-ci.yaml",
    "fedora-ci.yml",
    "fedora-ci.toml",
]

__all__ = [
    "TestEnv",
]


class TestEnv(abc.ABC):
    """
    Container for various test environment information.
    """

    _registry: ClassVar[list[type[TestEnv]]] = []
    """The collection of ``TestEnv`` types supported."""
    _order: ClassVar[int] = 50
    """The preference order of the current ``TestEnv`` type."""

    custom_results: bool = False
    """Whether we are using custom results."""

    @classmethod
    def __init_subclass__(cls) -> None:
        cls._registry.append(cls)

    @functools.cached_property
    def results(self) -> Results:
        """
        Main interface to interact with custom tmt test results.
        """
        from ..results import Results  # noqa: PLC0415

        if not self.custom_results:
            logger.warning(
                "The custom results were not initialized at the construction time.",
            )

        val = Results(self)
        _ = val["/"]
        val.save()
        return val

    @property
    def main_result(self) -> TmtResult:
        """
        Shortcut to main test's results.
        """
        return self.results["/"]

    @functools.cached_property
    def env_file(self) -> Path | None:
        """
        Environment file persistent across tests.
        """
        env_file = os.environ.get("TMT_PLAN_ENVIRONMENT_FILE")
        return Path(env_file) if env_file else None

    def save_env(self, name: str, value: Any) -> None:  # noqa: ANN401
        """
        Save an environment variable across tests.
        """
        if not self.env_file:
            return
        with self.env_file.open("a") as f:
            f.write(f"{name}={value!s}\n")

    @functools.cached_property
    def workdir(self) -> Path:
        """
        Get or generate a temporary workdir used across tests.

        Avoid using paths like ``TMT_PLAN_DATA`` because we do not want these to be
        synced back to testing-farm artifact storage.

        We default to ``/var/tmp`` since the default ``/tmp`` may not have enough
        storage. The user would be responsible for sanitizing the workdir in this case.
        """
        workdir = os.environ.get("WORKDIR")
        if not workdir:
            workdir = tempfile.mkdtemp(
                prefix="tmt-test-workdir-",
                dir=os.environ.get("TMPDIR", "/var/tmp"),  # noqa: S108
            )
            self.save_env("WORKDIR", workdir)
        logger.info("Temporary workdir: %s", workdir)
        return Path(workdir)

    @functools.cached_property
    def test_data(self) -> Path:
        """
        The ``TMT_TEST_DATA`` path.
        """
        return Path(os.environ.get("TMT_TEST_DATA", "."))

    @functools.cached_property
    def plan_data(self) -> Path:
        """
        The ``TMT_PLAN_DATA`` path.
        """
        return Path(os.environ.get("TMT_PLAN_DATA", "."))

    @property
    @abc.abstractmethod
    def git_dir(self) -> Path:
        """
        Package's git workdir.

        The original spec file and other auxiliary files should be here.
        """

    # TODO: This would not be needed with the tmt artifacts
    @abc.abstractmethod
    def get_rpms(self) -> None:
        """
        Download the rpm artifacts.

        The rpms are expected to be downloaded in the ``workdir`` for now.
        """

    @functools.cached_property
    def spec_file(self) -> Path:
        """
        Original spec file associated with the artifacts.
        """
        if spec_file_env := os.environ.get("SPEC_FILE"):
            return Path(spec_file_env)

        discovered_spec_files = list(self.git_dir.glob("*.spec"))
        if len(discovered_spec_files) > 1:
            logger.warning("More than 1 spec file found, using only the first one.")
        if not discovered_spec_files:
            logger.error("No spec file found?")
            raise SystemExit(1)
        spec_file = discovered_spec_files[0]
        logger.info("Spec file: %s", spec_file)
        self.save_env("SPEC_FILE", spec_file)
        return spec_file

    @property
    def srpm_name(self) -> str:
        """
        Base name of the pacakge/srpm.
        """
        # Getting the name from the spec file should be less costly route
        return self.spec_file.stem

    @functools.cached_property
    def rpms(self) -> list[Path]:
        """
        Current test's rpm files.
        """
        if rpm_file_env := os.environ.get("RPM_FILES"):
            # In case the `RPM_FILES` are relative, then use workdir as anchor
            # Otherwise it should not matter
            return list(self.workdir.glob(rpm_file_env))

        # TODO: Get the rpms from the artifacts instead
        self.get_rpms()
        self.save_env("RPM_FILES", f"{self.workdir}/*.rpm")
        rpms = list(self.workdir.glob("*.rpm"))
        if not rpms:
            logger.error("No rpms were downloaded!")
            raise SystemExit(1)
        return rpms

    @property
    def srpm(self) -> Path:
        """
        The source rpm file.
        """
        try:
            return next(rpm for rpm in self.rpms if rpm.name.endswith(".src.rpm"))
        except StopIteration:
            logger.error("SRPM file not found!")
            raise SystemExit(1) from None

    @property
    def binary_rpms(self) -> Iterable[Path]:
        """
        Just the binary rpms.
        """
        for rpm in self.rpms:
            if rpm.name.endswith(".src.rpm"):
                continue
            yield rpm

    @functools.cached_property
    def config_file(self) -> Path | None:
        """
        The fedora-ci config file.
        """
        for ci_file_name in CI_CONFIG_FILES:
            if (ci_file := self.git_dir / ci_file_name).exists():
                logger.info("Found config file %s", ci_file_name)
                return ci_file
        logger.info("No fedora-ci config files.")
        return None

    @functools.cached_property
    def config(self) -> dict[str, Any] | None:
        """
        Contents of the ``config_file``.
        """
        from ruamel.yaml import YAML

        if sys.version_info < (3, 11):
            import tomli as tomllib
        else:
            import tomllib  # noqa: PLC0415

        if not self.config_file:
            return None

        with self.config_file.open("rb") as f:
            if self.config_file.suffix == ".toml":
                config = tomllib.load(f)
            elif self.config_file.suffix in [".yaml", ".yml"]:
                config = YAML().load(f)
            else:
                msg = "Trying to load a file not listed in CI_CONFIG_FILES"
                raise AssertionError(msg)
        if config is None:
            return None
        if not isinstance(config, dict):
            logger.warning("Config file is in an unexpected format: %s", type(config))
            return None

        logger.info("Config file content:\n%s", self.config_file.read_text())
        return config

    @functools.cache
    def get_config(self, section: str) -> dict[str, Any] | None:
        """
        Get the ``tools.{section}`` section of the ``config``.
        """
        if not self.config:
            return None
        if not (tools := self.config.get("tools")):
            logger.info("No `tools` section found")
            return None
        if not (config := tools.get(section)):
            logger.info("No `tools.%s` section found", section)
            return None
        assert isinstance(config, dict)
        return config

    @classmethod
    @abc.abstractmethod
    def is_valid_env(cls) -> bool:
        """
        Check if the current environment belongs to the current ``TestEnv`` type.
        """

    @classmethod
    def from_env_variables(cls, *, custom_results: bool = False) -> TestEnv:
        """
        Get the ``TestEnv`` from the current environment.

        :param custom_results: whether custom tmt test results are used
        """
        for test_env_cls in sorted(
            cls._registry,
            key=lambda kls: kls._order,  # noqa: SLF001
            reverse=True,
        ):
            if not test_env_cls.is_valid_env():
                continue
            test_env = test_env_cls()
            if custom_results:
                test_env.custom_results = True
                # Explicitly initialize the main result so that it would not be
                # shown as an error when not present.
                test_env.main_result  # noqa: B018
            return test_env_cls()
        # TODO(python3.11): This should be `assert_never`
        raise AssertionError


class CachedEnv(TestEnv):
    """
    Test environment that has been previously prepared.
    """

    _order = 0

    @classmethod
    def is_valid_env(cls) -> bool:
        return True

    @property
    def git_dir(self) -> Path:
        # TODO: This should have a better path name
        return self.workdir / "dist-git"

    def get_rpms(self) -> None:
        # Nothing to do the rpms should already be there
        pass
