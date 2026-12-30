"""Offline checks. The app opens a list and never picks a file on the user's behalf."""
from html.parser import HTMLParser
from pathlib import Path
from unittest import TestCase
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android/app/src/main"
PAGE = "https://github.com/tagundo/elichika/releases"
LABELS = ("View releases", "배포 목록 보기", "リリース一覧")


class HelpLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a" and dict(attrs).get("id") == "elichika-releases":
            self.links.append(dict(attrs))


class ReleaseLinks(TestCase):
    def test_android_about_reuses_connection_help(self):
        self.assertIn(f"]({PAGE})", (ROOT / "README.md").read_text())
        sources = ANDROID / "java/com/tagundo/elichika"
        helper = (sources / "ConnectionHelp.kt").read_text()
        self.assertIn(f'GAME_PAGE = "{PAGE}"', helper)
        self.assertIn("fun openReleases() = open(Intent(Intent.ACTION_VIEW, Uri.parse(GAME_PAGE)))", helper)
        main = (sources / "MainActivity.kt").read_text().split("private fun showAbout()", 1)[1].split("\n    }", 1)[0]
        self.assertIn("setNeutralButton(R.string.about_releases)", main)
        self.assertIn("connectionHelp.openReleases()", main)
        for lang, label in zip(("", "-ko", "-ja"), LABELS):
            root = ElementTree.parse(ANDROID / f"res/values{lang}/strings.xml")
            self.assertEqual(root.findtext("string[@name='about_releases']"), label)

    def test_mac_about_link(self):
        swift = (ROOT / "macos/App/ElichikaApp.swift").read_text()
        self.assertIn(f'if case .about = presentation, let url = URL(string: "{PAGE}")', swift)
        self.assertIn('Label(model.text("' + '", "'.join(LABELS) + '")', swift)
        self.assertEqual(swift.count('accessibilityIdentifier("console.releases")'), 1)

    def test_integrated_help_opens_project_list_in_browser(self):
        parser = HelpLinks()
        html = (ROOT / "ios/python/elichika_ios/web/management.html").read_text()
        about = html.split('<h2 data-t="about">', 1)[1].split("</section>", 1)[0]
        parser.feed(about)
        self.assertEqual(len(parser.links), 1)
        link = parser.links[0]
        self.assertEqual(link["href"], PAGE)
        self.assertEqual(link["target"], "_blank")
        self.assertEqual(set(link["rel"].split()), {"noopener", "noreferrer"})
        self.assertEqual(link["data-t"], "viewReleases")
