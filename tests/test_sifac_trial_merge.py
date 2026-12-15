from copy import deepcopy
from unittest import TestCase
from ci.sifac_trial_merge import add_or_extend


class CompatibleTrial(TestCase):
    def setUp(self):
        self.old = dict(fresh=True, replaces=["a"], song=dict(
            live_id=94240, title="trial", catalogs=["installed"], stages=[],
            file="first", sha256="one"))
        self.active = dict(songs=[self.old], stages=[])
        self.new = deepcopy(self.old)
        self.new["song"].update(file="second", sha256="two")
        self.new["replaces"].append("b")

    def test_add_or_improve(self):
        other = deepcopy(self.new)
        other["song"].update(live_id=94241, file="third", sha256="three")
        add_or_extend(self.active, other)
        add_or_extend(self.active, self.new)
        self.assertEqual(self.active["songs"], [self.new, other])
        self.assertEqual(self.old["replaces"], ["a"])

    def test_reject_incompatible(self):
        for values in (dict(catalogs=["different"]), dict(title="other"), dict(stages=[1]),
                       dict(file="first"), dict(sha256="one")):
            row = deepcopy(self.new)
            row["song"].update(values)
            with self.assertRaises(ValueError):
                add_or_extend(self.active, row)
        for values in (dict(replaces=["a"]), dict(replaces=["b"]), dict(fresh=False)):
            with self.assertRaises(ValueError):
                add_or_extend(self.active, dict(self.new, **values))
        self.assertEqual(self.active["songs"], [self.old])

    def test_leave_multi_stage_alone(self):
        self.active["songs"].append(deepcopy(self.old))
        with self.assertRaises(ValueError):
            add_or_extend(self.active, self.new)
