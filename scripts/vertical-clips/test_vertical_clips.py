"""Behavior tests for check-clip, soak-report and install-aitum-vertical.

Intent: the task's checks (a saved clip is 1080x1920 and holds 60 s; a soak has
no crash, 0 lagged frames and under one extra core; the install keeps a backup,
takes the stream-edit lock, refuses while OBS runs and rolls back cleanly).
Run: python3 -I -m unittest scripts/vertical-clips/test_vertical_clips.py
"""
import importlib.machinery, importlib.util, os, shutil, subprocess, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(HERE, name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def put(path, text):
    with open(path, "w") as f:
        f.write(text)


def get(path):
    with open(path) as f:
        return f.read()


def make_clip(path, w, h, secs):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=size={w}x{h}:rate=10:duration={secs}", "-pix_fmt", "yuv420p", path], check=True)


class CheckClip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp()
        cls.mod = load("check-clip")
        cls.good = os.path.join(cls.t, "good.mp4"); make_clip(cls.good, 1080, 1920, 60)
        cls.wide = os.path.join(cls.t, "wide.mp4"); make_clip(cls.wide, 1920, 1080, 60)
        cls.short = os.path.join(cls.t, "short.mp4"); make_clip(cls.short, 1080, 1920, 20)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.t)

    def test_good_clip_passes(self):
        self.assertEqual(self.mod.check(self.good), [])

    def test_landscape_clip_fails_on_size(self):
        self.assertEqual(self.mod.check(self.wide), ["size is 1920x1080, expected 1080x1920"])

    def test_short_clip_fails_on_length(self):
        p = self.mod.check(self.short)
        self.assertEqual(len(p), 1)
        self.assertIn("length is 20.0 s", p[0])

    def test_truncated_file_fails(self):
        bad = os.path.join(self.t, "bad.mp4")
        with open(self.good, "rb") as f:
            data = f.read()
        with open(bad, "wb") as f:
            f.write(data[:len(data) // 2])
        self.assertTrue(self.mod.check(bad))


LOG_OK = ("Video stopped, number of skipped frames due to encoding lag: 0/216000 (0.0%)\n"
          "Output 'adv_file_output': Number of lagged frames due to rendering lag/stalls: 0/216000 (0.0%)\n")


class SoakReport(unittest.TestCase):
    mod = load("soak-report")

    def test_clean_log_passes(self):
        self.assertEqual(self.mod.frame_problems(LOG_OK), [])

    def test_lagged_frames_fail(self):
        log = LOG_OK.replace("lag/stalls: 0/", "lag/stalls: 12/")
        self.assertEqual(self.mod.frame_problems(log), ["12 lagged frames of 216000"])

    def test_skipped_frames_fail(self):
        log = LOG_OK.replace("encoding lag: 0/", "encoding lag: 3/")
        self.assertEqual(self.mod.frame_problems(log), ["3 skipped frames of 216000"])

    def test_log_without_counts_fails(self):
        self.assertEqual(len(self.mod.frame_problems("recording started\n")), 2)

    def test_cpu_budget_is_under_one_core_extra(self):
        self.assertEqual(self.mod.cpu_problems("40\n60\n", 10), [])
        self.assertEqual(len(self.mod.cpu_problems("120\n130\n", 10)), 1)

    def test_only_new_obs_crash_reports_count(self):
        d = tempfile.mkdtemp()
        try:
            old = os.path.join(d, "OBS-old.ips"); put(old, "")
            os.utime(old, (1000, 1000))
            other = os.path.join(d, "Safari-new.ips"); put(other, "")
            self.assertEqual(self.mod.crash_problems(d, 5000), [])
            put(os.path.join(d, "OBS-new.ips"), "")
            self.assertEqual(self.mod.crash_problems(d, 5000), ["crash report OBS-new.ips"])
        finally:
            shutil.rmtree(d)


class Install(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.obs = os.path.join(self.t, "obs-studio")
        os.makedirs(os.path.join(self.obs, "basic/scenes"))
        os.makedirs(os.path.join(self.obs, "logs"))
        os.makedirs(os.path.join(self.obs, "plugin_config/obs-browser"))
        put(os.path.join(self.obs, "basic/scenes/Live Stream.json"), "ORIGINAL")
        put(os.path.join(self.obs, "logs/x.txt"), "log")
        self.plugin = os.path.join(self.t, "aitum-vertical.plugin")
        os.makedirs(os.path.join(self.plugin, "Contents"))
        put(os.path.join(self.plugin, "Contents/Info.plist"), "p")
        # A uniquely named link to sleep stands in for a running OBS.
        self.procname = "obsfake%d" % os.getpid()
        self.bin = os.path.join(self.t, self.procname)
        os.symlink("/bin/sleep", self.bin)
        self.env = dict(os.environ, OBS_DIR=self.obs, BACKUP_ROOT=os.path.join(self.t, "bk"),
                        STREAM_EDIT_LOCK=os.path.join(self.t, "lock"), OBS_PROCESS_NAME=self.procname)

    def tearDown(self):
        shutil.rmtree(self.t)

    def run_cli(self, *args):
        return subprocess.run([os.path.join(HERE, "install-aitum-vertical"), *args],
                              env=self.env, capture_output=True, text=True)

    def test_refuses_without_confirmation(self):
        r = self.run_cli("install", "--plugin", self.plugin)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--confirmed-offline", r.stderr)

    def test_refuses_while_obs_runs(self):
        p = subprocess.Popen([self.bin, "30"])
        try:
            time.sleep(0.3)
            r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline")
        finally:
            p.kill(); p.wait()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("OBS is running", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins")))

    def test_refuses_while_lock_held_and_leaves_it(self):
        os.mkdir(self.env["STREAM_EDIT_LOCK"])
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline")
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.isdir(self.env["STREAM_EDIT_LOCK"]))
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins")))

    def test_install_backs_up_then_rollback_restores(self):
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.env["STREAM_EDIT_LOCK"]), "lock released")
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "plugins/aitum-vertical.plugin/Contents/Info.plist")))
        bk = os.path.join(self.t, "bk", os.listdir(os.path.join(self.t, "bk"))[0])
        self.assertTrue(os.path.isfile(os.path.join(bk, "basic/scenes/Live Stream.json")))
        self.assertFalse(os.path.exists(os.path.join(bk, "logs")), "logs are not backed up")
        self.assertFalse(os.path.exists(os.path.join(bk, "plugin_config/obs-browser")))
        # The plugin's own edits to the collection, and a new file, must be undone.
        put(os.path.join(self.obs, "basic/scenes/Live Stream.json"), "EDITED")
        put(os.path.join(self.obs, "basic/scenes/new.json"), "x")
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins/aitum-vertical.plugin")))
        self.assertEqual(get(os.path.join(self.obs, "basic/scenes/Live Stream.json")), "ORIGINAL")
        self.assertFalse(os.path.exists(os.path.join(self.obs, "basic/scenes/new.json")))
        self.assertTrue(os.path.isdir(os.path.join(self.obs, "plugin_config/obs-browser")), "browser cache kept")
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "logs/x.txt")))

    def test_dry_run_writes_nothing(self):
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "bk")))
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins")))


if __name__ == "__main__":
    unittest.main()
