
import os, shutil
import json
from pathlib import Path

from .DocWalker import DocWalker
from .Examples import ExampleEmbedder, publish_readouts
from .Demos import DemoPortfolio
from ..Formatters.TemplateEngine import ResourceLocator

__all__ = [
    "DocBuilder"
]

class DocBuilder:
    """
    A documentation builder class that uses a `DocWalker`
    to build documentation, but which also has support for more
    involved use cases, like setting up a `_config.yml` or other
    documentation template things.


    :related: .DocWalker.DocWalker, .DocWalker.ModuleWriter, .DocWalker.ClassWriter,
              .DocWalker.FunctionWriter, .DocWalker.MethodWriter, .DocWalker.ObjectWriter, .DocWalker.IndexWriter
    """

    defaults_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
    default_config_file="_config.yml"

    def __init__(self,
                 packages=None,
                 config=None,
                 target=None,
                 root=None,
                 config_file=None,
                 templates_directory=None,
                 examples_directory=None,
                 tests_directory=None,
                 readme=None,
                 readouts=None,
                 demos=None
                 ):
        """
        :param packages: list of package configs to write
        :type packages: Iterable[str|dict]
        :param config: parameters for _config.yml file
        :type config: dict
        :param target: target directory to which files should be written
        :type target: str
        :param root: root directory
        :type root: str
        :param root: root directory
        :type root: str
        :param readouts: embed stored example output (made by ``ci/build_readouts.py``) into the pages: the
            store's directory, or a dict with ``store`` and any of ``strict``, ``lazy``, ``url_template``,
            ``stylesheet_url_template``. Nothing is executed during the documentation build.
        :type readouts: str | dict | None
        :param demos: a demo folder or DemoPortfolio options including ``directory``.
            By default, discover ``<root>/ci/demos`` when present; ``False`` disables
            publication. Copy the portable demo tree into ``<target>/demos`` and
            build its index/downloads without executing notebooks or scripts.
        :type demos: str | os.PathLike | dict | bool | None
        """
        self.packages = packages
        self.readouts = readouts
        self.demos = demos
        self.embedder = None
        self.config = config
        self.target = target
        self.root = root
        self.template_dir=self.get_template_locator(templates_directory, use_repo_templates='gh_repo' in self.config)
        self.examples_dir=examples_directory
        self.tests_directory=tests_directory
        self.config_file=self.default_config_file if config_file is None else config_file

        if isinstance(readme, str):
            if os.path.isfile(readme):
                with open(readme) as r:
                    readme = r.read()
        self.readme=readme

    default_template_extension = 'templates'
    default_repo_extension = 'repo_templates'
    def get_template_locator(self, template_directory, use_repo_templates=False):
        """
        **LLM Docstring**

        Builds the resource search path used to locate documentation templates.

        Bundled paths are rooted in Docs/resources. When repository templates are enabled, `repo_templates` is searched before `templates`.

        :param template_directory: an optional custom template directory or existing locator
        :type template_directory: None | str | Iterable[str] | ResourceLocator

        :param use_repo_templates: whether repository-specific templates should be searched before the defaults
        :type use_repo_templates: bool
        :return: an existing locator unchanged, or a locator combining custom and bundled template directories
        :rtype: ResourceLocator
        """
        if not isinstance(template_directory, ResourceLocator):
            template_extension = [self.default_template_extension]
            if use_repo_templates:
                template_extension = [self.default_repo_extension] + template_extension
            tdirs = [self.defaults_root]
            if template_directory is not None:
                if isinstance(template_directory, str):
                    template_directory = [template_directory]
                template_directory = list(template_directory)
                tdirs = list(template_directory) + tdirs
                template_directory = ResourceLocator([template_directory, (tdirs, template_extension)])
            else:
                template_directory = ResourceLocator([(tdirs, template_extension)])
        return template_directory

    config_defaults = {
        "theme":"McCoyGroup/finx",
        "gh_username":"McCoyGroup-bot",
        "footer": ""
    }
    def load_config(self):
        """
        Loads the config file to be used and fills in template parameters

        :return:
        :rtype:
        """
        cfg = self.config_defaults.copy()
        if self.config is not None:
            cfg.update(**self.config)
        demo_options = self.get_demo_options()
        cfg["demo_link"] = (
            "  - url: {}\n    title: Demos".format(json.dumps(str(cfg.get("url", "")).rstrip("/") + "/demos/"))
            if demo_options is not None else ""
        )
        self.config = cfg

        test_cfg = self.template_dir.locate(self.config_file)
        cfg_file = self.config_file if os.path.isfile(self.config_file) else (
            test_cfg if os.path.isfile(test_cfg) else self.template_dir.locate('_config.yml')
        )

        if os.path.isfile(cfg_file):
            print('reading config template from {}'.format(cfg_file))
            with open(cfg_file) as config_dump:
                cfg_string = config_dump.read().format(**cfg)

            return cfg_string

    def create_layout(self):
        """
        Creates the documentation layout that will be expanded upon by
        a `DocWalker`

        :return:
        :rtype:
        """

        if self.config is not None:
            conf = self.load_config()
            if isinstance(conf, str):
                config_file = os.path.join(self.target, '_config.yml') # hard coded for now, can change later
                print('writing config file to {}'.format(config_file))
                try:
                    os.makedirs(os.path.dirname(config_file))
                except OSError:
                    pass
                with open(config_file, 'w') as out:
                    out.write(conf)

        for fname in ['404.html', 'Contributing.md', 'Gemfile']:
            conf_file = os.path.join(self.target, fname)  # hard coded for now, can change later
            base_file = self.template_dir.locate(fname)
            if not os.path.isfile(conf_file) and base_file is not None and os.path.isfile(base_file):
                print('writing {} file to {}'.format(fname, conf_file))
                try:
                    os.makedirs(os.path.dirname(conf_file))
                except OSError:
                    pass
                shutil.copy(base_file, conf_file)

        # do other layout stuff maybe in the future?

    def load_walker(self):
        """
        Loads the `DocWalker` used to write docs.
        A hook that can be overriden to sub in different walkers.

        :return:
        :rtype:
        """
        return DocWalker(
            out=self.target,
            description=self.readme,
            template_locator=self.template_dir,
            examples_directory=self.examples_dir,
            tests_directory=self.tests_directory,
            examples_processor=self.load_embedder(),
            **self.config
        )

    def load_embedder(self):
        """
        Creates the `ExampleEmbedder` for the ``readouts`` setting (``None`` when it isn't set).
        A hook that can be overridden.
        """
        if self.readouts is None:
            self.embedder = None
        else:
            opts = {"store": self.readouts} if isinstance(self.readouts, (str, os.PathLike)) else dict(self.readouts)
            self.embedder = ExampleEmbedder(opts.pop("store"), **opts)
        return self.embedder

    def finish_readouts(self):
        """Reports embedding problems (raising if ``strict``) and publishes the store next to the pages."""
        if self.embedder is None:
            return None
        problems = self.embedder.finish()
        dest = publish_readouts(self.embedder.store, self.target)
        print("embedded {} readout(s) ({} problem(s)); store published at {}".format(
            len(self.embedder.embedded), len(problems), dest))
        return problems

    def get_demo_options(self):
        """Resolve optional portfolio inputs without writing or executing anything."""
        if self.demos is False:
            return None
        default = None if self.root is None else Path(self.root) / "ci" / "demos"
        if self.demos is None:
            if default is None or not default.is_dir():
                return None
            options = {"directory": default}
        else:
            options = dict(self.demos) if isinstance(self.demos, dict) else {"directory": self.demos}
        source = options.pop("directory", default)
        if source is None:
            raise ValueError("Demo publication requires a directory or a documentation root")
        source = Path(source).resolve()
        if not source.is_dir():
            raise NotADirectoryError(source)
        options["directory"] = source
        return options

    def finish_demos(self):
        """Publish a self-contained demo tree beside the API documentation."""
        options = self.get_demo_options()
        if options is None:
            return None
        source = options.pop("directory")
        destination = (Path(self.target) / "demos").resolve()
        if source.is_relative_to(destination) or destination.is_relative_to(source):
            raise ValueError("Demo source and publication folders must be separate")
        shutil.copytree(source, destination, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".demo", ".git", "__pycache__",
                                                     ".ipynb_checkpoints", ".DS_Store", "*.pyc"))
        options.setdefault("templates_directory", self.template_dir)
        options.setdefault("title", str(self.config.get("path", self.config.get("title", "Scientific"))) + " demos")
        DemoPortfolio(destination, **options).build()
        print("demo portfolio published at {}".format(destination))
        return destination

    def build(self):
        """
        Writes documentation layout to `self.target`

        :return:
        :rtype:
        """
        print("using templates from {}".format(self.template_dir))
        print("using examples from {}".format(self.examples_dir))
        self.create_layout()
        walker = self.load_walker()
        result = walker.write(self.packages)
        self.finish_readouts()
        self.finish_demos()
        return result
