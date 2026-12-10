/* A headless libobs program that loads the Person Blur bundle into a real OBS release's
 * libobs (OpenGL renderer) and either renders a still through the filter to a PPM, or plays a
 * video through OBS's own video thread and reports its render time.
 *
 *   pb-harness --obs-app OBS.app --plugin person-blur.plugin still --input a.png --out a.ppm
 *              [--frames 20] [--no-filter] [--set key=value ...]
 *   pb-harness --obs-app OBS.app --plugin person-blur.plugin bench --input clip.mp4
 *              [--seconds 20] [--no-filter] [--set key=value ...]
 */
#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <obs.h>

static const char *arg_obs_app, *arg_plugin, *arg_mode, *arg_input, *arg_out;
static int arg_frames = 20, arg_seconds = 20, arg_filter = 1, arg_w = 1280, arg_h = 720;
static const char *arg_sets[64];
static int n_sets;

static void log_cb(int level, const char *fmt, va_list args, void *param)
{
	(void)param;
	const char *tag = level <= LOG_ERROR ? "ERROR" : level <= LOG_WARNING ? "WARN" : level <= LOG_INFO ? "INFO" : "DEBUG";
	if (level > LOG_INFO)
		return;
	printf("[obs %s] ", tag);
	vprintf(fmt, args);
	printf("\n");
}

static void load_module(const char *bundle, const char *name)
{
	char bin[2048], data[2048];
	snprintf(bin, sizeof bin, "%s/Contents/MacOS/%s", bundle, name);
	snprintf(data, sizeof data, "%s/Contents/Resources", bundle);
	obs_module_t *m = NULL;
	int rc = obs_open_module(&m, bin, data);
	if (rc != MODULE_SUCCESS) {
		printf("cannot open module %s: %d\n", bundle, rc);
		exit(2);
	}
	if (!obs_init_module(m)) {
		printf("cannot init module %s\n", bundle);
		exit(2);
	}
}

static void apply_sets(obs_data_t *d)
{
	for (int i = 0; i < n_sets; i++) {
		char *kv = strdup(arg_sets[i]);
		char *eq = strchr(kv, '=');
		*eq++ = 0;
		char *end;
		if (!strcmp(eq, "true") || !strcmp(eq, "false")) {
			obs_data_set_bool(d, kv, !strcmp(eq, "true"));
		} else if (strchr(eq, '.')) {
			obs_data_set_double(d, kv, atof(eq));
		} else {
			long v = strtol(eq, &end, 10);
			obs_data_set_int(d, kv, v);
		}
		free(kv);
	}
}

static pthread_mutex_t cap_lock = PTHREAD_MUTEX_INITIALIZER;
static int cap_count;
static int cap_done;

static void raw_cb(void *param, struct video_data *frame)
{
	(void)param;
	pthread_mutex_lock(&cap_lock);
	cap_count++;
	if (cap_count == arg_frames && !cap_done) {
		FILE *f = fopen(arg_out, "wb");
		fprintf(f, "P6\n%d %d\n255\n", arg_w, arg_h);
		for (int y = 0; y < arg_h; y++) {
			const uint8_t *row = frame->data[0] + (size_t)y * frame->linesize[0];
			for (int x = 0; x < arg_w; x++)
			{
				/* The raw RGBA output of this libobs path holds blue first; an unfiltered
				 * still shows it too, so the swap is the capture's, not the filter's. */
				uint8_t px[3] = {row[x * 4 + 2], row[x * 4 + 1], row[x * 4]};
				fwrite(px, 1, 3, f);
			}
		}
		fclose(f);
		cap_done = 1;
	}
	pthread_mutex_unlock(&cap_lock);
}

int main(int argc, char **argv)
{
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--obs-app")) arg_obs_app = argv[++i];
		else if (!strcmp(argv[i], "--plugin")) arg_plugin = argv[++i];
		else if (!strcmp(argv[i], "--input")) arg_input = argv[++i];
		else if (!strcmp(argv[i], "--out")) arg_out = argv[++i];
		else if (!strcmp(argv[i], "--frames")) arg_frames = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--seconds")) arg_seconds = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--width")) arg_w = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--height")) arg_h = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--no-filter")) arg_filter = 0;
		else if (!strcmp(argv[i], "--set")) arg_sets[n_sets++] = argv[++i];
		else arg_mode = argv[i];
	}
	if (!arg_obs_app || !arg_plugin || !arg_mode || !arg_input) {
		fprintf(stderr, "usage: see the file header\n");
		return 1;
	}
	int still = !strcmp(arg_mode, "still");

	setvbuf(stdout, NULL, _IOLBF, 0);
	base_set_log_handler(log_cb, NULL);
	char path[2048];
	if (!obs_startup("en-US", NULL, NULL)) return 2;
	snprintf(path, sizeof path, "%s/Contents/Frameworks/libobs.framework/Resources/", arg_obs_app);
	obs_add_data_path(path);

	struct obs_video_info ovi = {
		.graphics_module = "libobs-opengl.dylib",
		.fps_num = 30, .fps_den = 1,
		.base_width = arg_w, .base_height = arg_h,
		.output_width = arg_w, .output_height = arg_h,
		.output_format = still ? VIDEO_FORMAT_RGBA : VIDEO_FORMAT_NV12,
		.adapter = 0,
		.gpu_conversion = !still,
		.colorspace = VIDEO_CS_709,
		.range = still ? VIDEO_RANGE_FULL : VIDEO_RANGE_PARTIAL,
		.scale_type = OBS_SCALE_BICUBIC,
	};
	int rc = obs_reset_video(&ovi);
	if (rc != OBS_VIDEO_SUCCESS) {
		printf("obs_reset_video failed: %d\n", rc);
		return 2;
	}
	snprintf(path, sizeof path, "%s/Contents/PlugIns/image-source.plugin", arg_obs_app);
	load_module(path, "image-source");
	snprintf(path, sizeof path, "%s/Contents/PlugIns/obs-ffmpeg.plugin", arg_obs_app);
	load_module(path, "obs-ffmpeg");
	snprintf(path, sizeof path, "%s/Contents/PlugIns/obs-filters.plugin", arg_obs_app);
	load_module(path, "obs-filters");
	load_module(arg_plugin, "person-blur");
	obs_post_load_modules();

	obs_data_t *ss = obs_data_create();
	obs_source_t *src;
	if (still) {
		obs_data_set_string(ss, "file", arg_input);
		src = obs_source_create("image_source", "input", ss, NULL);
	} else {
		obs_data_set_string(ss, "local_file", arg_input);
		obs_data_set_bool(ss, "is_local_file", true);
		obs_data_set_bool(ss, "looping", true);
		obs_data_set_bool(ss, "hw_decode", true);
		src = obs_source_create("ffmpeg_source", "input", ss, NULL);
	}
	obs_scene_t *scene = obs_scene_create("scene");
	obs_sceneitem_t *item = obs_scene_add(scene, src);
	(void)item;
	obs_source_t *filter = NULL;
	if (arg_filter) {
		obs_data_t *fs = obs_data_create();
		apply_sets(fs);
		filter = obs_source_create(getenv("PB_CONTROL_FILTER") ? getenv("PB_CONTROL_FILTER") : "person_blur_filter", "person-blur", fs, NULL);
		if (!filter) {
			printf("person_blur_filter did not create\n");
			return 3;
		}
		obs_source_filter_add(src, filter);
		obs_data_release(fs);
	}
	obs_set_output_source(0, obs_scene_get_source(scene));

	int exit_code = 0;
	if (still) {
		struct video_scale_info conv = {.format = VIDEO_FORMAT_RGBA, .width = arg_w, .height = arg_h, .range = VIDEO_RANGE_FULL, .colorspace = VIDEO_CS_709};
		obs_add_raw_video_callback(&conv, raw_cb, NULL);
		for (int i = 0; i < 600 && !cap_done; i++)
			usleep(100000);
		obs_remove_raw_video_callback(raw_cb, NULL);
		if (!cap_done) {
			printf("no frame captured\n");
			exit_code = 4;
		} else {
			printf("wrote %s after %d frames\n", arg_out, arg_frames);
		}
	} else {
		sleep(3);
		uint32_t t0 = obs_get_total_frames(), l0 = obs_get_lagged_frames();
		uint64_t sum = 0, max = 0;
		int n = 0;
		for (int i = 0; i < arg_seconds * 4; i++) {
			usleep(250000);
			uint64_t ns = obs_get_average_frame_time_ns();
			sum += ns;
			if (ns > max) max = ns;
			n++;
		}
		uint32_t frames = obs_get_total_frames() - t0, lagged = obs_get_lagged_frames() - l0;
		printf("bench filter=%d seconds=%d frames=%u lagged=%u mean_frame_ms=%.3f max_sampled_frame_ms=%.3f\n", arg_filter, arg_seconds,
		       frames, lagged, sum / (double)n / 1e6, max / 1e6);
	}

	/* obs_shutdown with a filter attached crashes in libobs's scene teardown in this harness,
	 * also with OBS's own color filter, so the program exits without it. */
	obs_set_output_source(0, NULL);
	fflush(stdout);
	_exit(exit_code);

}
