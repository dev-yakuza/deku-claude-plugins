"""1.2.0 R8b: history.method_facts — the repository facts policy.methods' signals read (tracked paths, dependency names
of the manifests, tag names). Pure parts on texts, then one real repository."""

import json
import os
import tempfile
import unittest

from gxengine import gitops, history
from gxengine.policy import methods


class ManifestNames(unittest.TestCase):

    def test_package_json(self):
        text = json.dumps({"name": "app", "dependencies": {"xstate": "^5"}, "devDependencies": {"fast-check": "3"},
                           "peerDependencies": {"react": "*"}, "scripts": {"test": "jest"}})
        self.assertEqual(sorted(history.manifest_names("web/package.json", text)), ["fast-check", "react", "xstate"])
        self.assertEqual(history.manifest_names("package.json", "{not json"), [])
        self.assertEqual(history.manifest_names("package.json", "[1]"), [])

    def test_pubspec(self):
        text = ("name: word_app\nenvironment:\n  sdk: '>=3.0.0'\ndependencies:\n  flutter:\n    sdk: flutter\n"
                "  flutter_bloc: ^8.1.0\n  # a comment\n  http: any\ndev_dependencies:\n  glados: ^1.1.0\n"
                "flutter:\n  uses-material-design: true\n")
        self.assertEqual(history.manifest_names("pubspec.yaml", text), ["flutter", "flutter_bloc", "http", "glados"])

    def test_requirements_and_pyproject(self):
        self.assertEqual(history.manifest_names("requirements-dev.txt", "# x\n-r base.txt\nhypothesis>=6\nrequests\n"),
                         ["hypothesis", "requests"])
        text = ('[project]\nname = "x"\ndependencies = [\n  "transitions>=0.9",\n  "attrs",\n]\n'
                '[tool.poetry.group.dev.dependencies]\nhypothesis = "^6"\n[tool.other]\nkey = 1\n')
        self.assertEqual(history.manifest_names("pyproject.toml", text), ["transitions", "attrs", "hypothesis"])
        self.assertEqual(history.manifest_names("Pipfile", '[packages]\nrequests = "*"\n[dev-packages]\nhypothesis = "*"\n'),
                         ["requests", "hypothesis"])

    def test_cargo_go_gem_mix_gradle_pom(self):
        self.assertEqual(history.manifest_names("Cargo.toml", '[package]\nname = "x"\n[dev-dependencies]\nproptest = "1"\n'),
                         ["proptest"])
        go = "module x\n\ngo 1.22\n\nrequire (\n\tgithub.com/looplab/fsm v1.0.1 // indirect\n\tpgregory.net/rapid v1.1.0\n)\n"
        got = history.manifest_names("go.mod", go)
        self.assertIn("looplab/fsm", got)
        self.assertIn("rapid", got)
        self.assertEqual(history.manifest_names("Gemfile", "source 'x'\ngem 'statesman', '~> 10'\n"), ["statesman"])
        self.assertEqual(history.manifest_names("mix.exs", "[{:stream_data, \"~> 0.6\", only: :test}]"), ["stream_data"])
        self.assertIn("jqwik", history.manifest_names("build.gradle", "testImplementation 'net.jqwik:jqwik:1.8.0'\n"))
        self.assertEqual(history.manifest_names("pom.xml", "<artifactId>jqwik</artifactId>"), ["jqwik"])
        self.assertEqual(history.manifest_names("README.md", "dependencies:\n  x: 1\n"), [])


class MethodFacts(unittest.TestCase):

    def test_unknown_without_a_manifest(self):
        f = history.method_facts(["lib/a.dart", "README.md"], [], lambda p: None)
        self.assertEqual(f, {"paths": ["README.md", "lib/a.dart"], "dependencies": None, "tags": []})
        self.assertEqual(history.method_facts(None, None, lambda p: None),
                         {"paths": None, "dependencies": None, "tags": None})

    def test_manifests_picked_shallow_first_and_not_vendored(self):
        paths = ["node_modules/x/package.json", "a/b/c/d/package.json", "web/package.json", "package.json"]
        self.assertEqual(history.method_manifests(paths), ["package.json", "web/package.json"])

    def test_the_signals_read_it(self):
        texts = {"pubspec.yaml": "dependencies:\n  flutter_bloc: ^8\ndev_dependencies:\n  glados: any\n"}
        f = history.method_facts(["pubspec.yaml", "test/goldens/home.png"], ["v1.0.0"], texts.get)
        self.assertEqual(f["dependencies"], ["flutter_bloc", "glados"])
        self.assertEqual(methods.signals("test", f), {"repo.goldens": True, "repo.property-library": True})
        self.assertEqual(methods.signals("design", f), {"repo.state-library": True})
        self.assertEqual(methods.signals("bug", f), {"repo.release-tags": True})


class AtACommit(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        from tests.helpers.gitrepo import GitRepo
        self.repo = GitRepo.create(self._tmp.name, files={"package.json": json.dumps({"devDependencies": {"fast-check": "3"}}),
                                                          "src/a.ts": "x\n"}, with_remote=False)
        self.repo.git("tag", "v1.2.0")
        git_dir = os.path.join(os.path.realpath(self.repo.path), ".git")
        self.sha = self.repo.git("rev-parse", "HEAD").strip()
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, self.sha, None, None,
                                     base_env=self.repo.env)

    def tearDown(self):
        self._tmp.cleanup()

    def test_tree_manifest_and_tags(self):
        self.assertEqual(history.method_facts_at(self.ctx, self.sha),
                         {"paths": ["package.json", "src/a.ts"], "dependencies": ["fast-check"], "tags": ["v1.2.0"]})

    def test_never_raises(self):
        f = history.method_facts_at(self.ctx, "0" * 40)
        self.assertIsNone(f["paths"])
        self.assertIsNone(f["dependencies"])
        self.assertEqual(f["tags"], ["v1.2.0"])


if __name__ == "__main__":
    unittest.main()
