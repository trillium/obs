"""Behavior tests for check-clip, soak-report and install-aitum-vertical.

Intent: the task's checks (a saved clip is 1080x1920 and holds 60 s; a soak has
no crash, 0 lagged frames and under one extra core; the install keeps a backup,
takes the stream-edit lock, refuses while OBS runs and rolls back cleanly).
Run: python3 -I scripts/vertical-clips/test_vertical_clips.py
"""
import sys
sys.dont_write_bytecode = True  # a .pyc would embed this checkout's absolute path
import json, importlib.machinery, importlib.util, os, shutil, subprocess, tempfile, time, unittest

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

    def test_corrupt_video_data_fails_decode(self):
        # Damage the middle of the file; the index at the end still probes fine.
        bad = os.path.join(self.t, "bad.mp4")
        with open(self.good, "rb") as f:
            data = bytearray(f.read())
        mid = len(data) // 2
        data[mid:mid + 4000] = os.urandom(4000)
        with open(bad, "wb") as f:
            f.write(data)
        problems = self.mod.check(bad)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("decode errors"), problems)


# Wording of OBS 32.2.1's libobs: the lagged and skipped lines appear only when above 0.
LOG_CLEAN = ("info: Output 'adv_file_output': stopping\n"
             "info: Output 'adv_file_output': Total frames output: 216000\n"
             "info: Total drawn frames: 216000\n")
LOG_LAGGED = LOG_CLEAN + "info: Number of lagged frames due to rendering lag/stalls: 12 (0.0%)\n"
LOG_SKIPPED = LOG_CLEAN + "info: Video stopped, number of skipped frames due to encoding lag: 3/216000 (0.0%)\n"


class SoakReport(unittest.TestCase):
    mod = load("soak-report")

    def test_clean_log_without_lag_lines_passes(self):
        self.assertEqual(self.mod.frame_problems(LOG_CLEAN), [])

    def test_lagged_frames_fail(self):
        self.assertEqual(self.mod.frame_problems(LOG_LAGGED), ["12 lagged frames"])

    def test_skipped_frames_fail(self):
        self.assertEqual(self.mod.frame_problems(LOG_SKIPPED), ["3 skipped frames"])

    def test_log_without_clean_stop_fails(self):
        self.assertEqual(len(self.mod.frame_problems("recording started\n")), 1)

    def test_missing_crash_folder_fails(self):
        self.assertEqual(len(self.mod.crash_problems("/nonexistent-crash-dir", 0)), 1)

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
        self.plugin = os.path.join(self.t, "vertical-canvas.plugin")
        os.makedirs(os.path.join(self.plugin, "Contents"))
        put(os.path.join(self.plugin, "Contents/Info.plist"), "p")
        # A uniquely named link to sleep stands in for a running OBS.
        self.procname = "obsfake%d" % os.getpid()
        self.bin = os.path.join(self.t, self.procname)
        os.symlink("/bin/sleep", self.bin)
        self.env = dict(os.environ, OBS_DIR=self.obs, BACKUP_ROOT=os.path.join(self.t, "bk"),
                        STREAM_EDIT_LOCK=os.path.join(self.t, "lock"), OBS_PROCESS_NAME=self.procname,
                        CLIPS_DIR=os.path.join(self.t, "clips"))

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
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "plugins/vertical-canvas.plugin/Contents/Info.plist")))
        bk = os.path.join(self.t, "bk", os.listdir(os.path.join(self.t, "bk"))[0])
        self.assertTrue(os.path.isfile(os.path.join(bk, "basic/scenes/Live Stream.json")))
        self.assertFalse(os.path.exists(os.path.join(bk, "logs")), "logs are not backed up")
        self.assertFalse(os.path.exists(os.path.join(bk, "plugin_config/obs-browser")))
        # The plugin's own edits to the collection, and a new file, must be undone.
        put(os.path.join(self.obs, "basic/scenes/Live Stream.json"), "EDITED")
        put(os.path.join(self.obs, "basic/scenes/new.json"), "x")
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("revert (edited since the backup): basic/scenes/Live Stream.json", r.stderr)
        self.assertIn("delete (added since the backup): basic/scenes/new.json", r.stderr)
        self.assertEqual(get(os.path.join(self.obs, "basic/scenes/Live Stream.json")), "EDITED", "refusal changes nothing")
        self.assertTrue(os.path.isdir(os.path.join(self.obs, "plugins/vertical-canvas.plugin")))
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline", "--allow-revert")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins/vertical-canvas.plugin")))
        self.assertEqual(get(os.path.join(self.obs, "basic/scenes/Live Stream.json")), "ORIGINAL")
        self.assertFalse(os.path.exists(os.path.join(self.obs, "basic/scenes/new.json")))
        self.assertTrue(os.path.isdir(os.path.join(self.obs, "plugin_config/obs-browser")), "browser cache kept")
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "logs/x.txt")))

    def test_rollback_with_nothing_edited_needs_no_flag_and_drops_the_canvas_config(self):
        self.assertEqual(self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline").returncode, 0)
        bk = os.path.join(self.t, "bk", os.listdir(os.path.join(self.t, "bk"))[0])
        self.assertEqual(self.run_cli("configure", "--confirmed-offline").returncode, 0)
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugin_config/vertical-canvas")))

    def test_rollback_lists_a_file_removed_since_the_backup(self):
        self.assertEqual(self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline").returncode, 0)
        bk = os.path.join(self.t, "bk", os.listdir(os.path.join(self.t, "bk"))[0])
        os.remove(os.path.join(self.obs, "basic/scenes/Live Stream.json"))
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("restore (removed since the backup): basic/scenes/Live Stream.json", r.stderr)

    def config_path(self):
        return os.path.join(self.obs, "plugin_config/vertical-canvas/config.json")

    def test_configure_writes_the_canvas_and_verify_passes(self):
        os.makedirs(os.path.dirname(self.config_path()))
        # An existing canvas that would stream, plus a key configure does not own.
        put(self.config_path(), json.dumps({"canvas": [{"width": 720, "height": 1280, "streaming_match_main": True,
            "stream_server": "rtmp://x/live", "stream_key": "k", "grid_mode": True,
            "stream_outputs": [{"stream_server": "rtmp://x/live", "enabled": True}]}]}))
        self.assertNotEqual(self.run_cli("verify").returncode, 0)
        r = self.run_cli("configure", "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        c = json.loads(get(self.config_path()))["canvas"][0]
        self.assertEqual((c["width"], c["height"], c["backtrack_seconds"]), (1080, 1920, 60))
        self.assertEqual(c["backtrack_path"], os.path.join(self.t, "clips"))
        self.assertEqual(c["stream_outputs"], [])
        self.assertNotIn("stream_server", c)
        self.assertTrue(c["grid_mode"], "other settings are kept")
        self.assertFalse(os.path.exists(self.env["STREAM_EDIT_LOCK"]), "lock released")
        r = self.run_cli("verify")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_verify_fails_when_the_canvas_could_stream(self):
        self.assertEqual(self.run_cli("configure", "--confirmed-offline").returncode, 0)
        cfg = json.loads(get(self.config_path()))
        cfg["canvas"][0]["stream_outputs"] = [{"stream_server": "rtmp://x/live", "enabled": True}]
        put(self.config_path(), json.dumps(cfg))
        r = self.run_cli("verify")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("stream output 'rtmp://x/live' is enabled", r.stderr)
        cfg["canvas"][0]["stream_outputs"] = []
        cfg["canvas"][0]["streaming_match_main"] = True
        put(self.config_path(), json.dumps(cfg))
        self.assertIn("streaming_match_main is on", self.run_cli("verify").stderr)

    def test_rollback_does_not_list_what_the_restore_keeps(self):
        self.assertEqual(self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline").returncode, 0)
        bk = os.path.join(self.t, "bk", os.listdir(os.path.join(self.t, "bk"))[0])
        os.makedirs(os.path.join(self.obs, "plugin_config/other-plugin"))
        put(os.path.join(self.obs, "plugin_config/other-plugin/c.json"), "{}")
        put(os.path.join(self.obs, "new-top-level.ini"), "x")
        r = self.run_cli("rollback", "--backup", bk, "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "plugin_config/other-plugin/c.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "new-top-level.ini")))

    def edit_config(self, **keys):
        self.assertEqual(self.run_cli("configure", "--confirmed-offline").returncode, 0)
        cfg = json.loads(get(self.config_path()))
        cfg["canvas"][0].update(keys)
        put(self.config_path(), json.dumps(cfg))
        return self.run_cli("verify")

    def test_verify_fails_on_a_top_level_stream_server(self):
        r = self.edit_config(stream_server="rtmp://x/live")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a stream_server is set", r.stderr)

    def test_verify_fails_on_another_hotkey_or_folder(self):
        r = self.edit_config(save_backtrack_hotkey=[{"key": "OBS_KEY_V"}], backtrack_path="/elsewhere")
        self.assertIn("hotkey is not Control+Option+C", r.stderr)
        self.assertIn("backtrack_path is '/elsewhere'", r.stderr)

    def test_verify_refuses_while_obs_runs(self):
        self.assertEqual(self.run_cli("configure", "--confirmed-offline").returncode, 0)
        p = subprocess.Popen([self.bin, "30"])
        try:
            time.sleep(0.3)
            r = self.run_cli("verify")
        finally:
            p.kill(); p.wait()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("OBS is running", r.stderr)

    def test_verify_fails_on_wrong_backtrack_or_size(self):
        self.assertEqual(self.run_cli("configure", "--confirmed-offline").returncode, 0)
        cfg = json.loads(get(self.config_path()))
        cfg["canvas"][0].update({"backtrack_seconds": 30, "height": 1080})
        put(self.config_path(), json.dumps(cfg))
        err = self.run_cli("verify").stderr
        self.assertIn("backtrack_seconds is 30", err)
        self.assertIn("size is 1080x1080", err)

    def test_configure_refuses_while_obs_runs(self):
        p = subprocess.Popen([self.bin, "30"])
        try:
            time.sleep(0.3)
            r = self.run_cli("configure", "--confirmed-offline")
        finally:
            p.kill(); p.wait()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.config_path()))

    def test_lock_held_flag_needs_the_lock(self):
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline", "--lock-held")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not exist", r.stderr)
        os.mkdir(self.env["STREAM_EDIT_LOCK"])
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline", "--lock-held")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isdir(self.env["STREAM_EDIT_LOCK"]), "a held lock stays held")

    def test_installs_the_bundle_out_of_a_release_pkg(self):
        root = os.path.join(self.t, "pkgroot")
        os.makedirs(os.path.join(root, "vertical-canvas.plugin/Contents"))
        put(os.path.join(root, "vertical-canvas.plugin/Contents/Info.plist"), "p")
        pkg = os.path.join(self.t, "vertical-canvas-macos-universal.pkg")
        subprocess.run(["pkgbuild", "--root", root, "--identifier", "test.vc", "--install-location",
                        "/Library/test", pkg], check=True, capture_output=True)
        r = self.run_cli("install", "--plugin", pkg, "--confirmed-offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.obs, "plugins/vertical-canvas.plugin/Contents/Info.plist")))

    def test_dry_run_writes_nothing(self):
        r = self.run_cli("install", "--plugin", self.plugin, "--confirmed-offline", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "bk")))
        self.assertFalse(os.path.exists(os.path.join(self.obs, "plugins")))


if __name__ == "__main__":
    unittest.main()
