-- Zoom to cursor for OBS 32 on macOS.
--
-- One hotkey ("Zoom to cursor: toggle") zooms the screen capture in the
-- current scene 2x, following the cursor, and fills the screen box exactly so
-- nothing outside it ever changes. The cursor is read through CoreGraphics
-- with LuaJIT FFI. See README.md.

local obs = obslua
local ffi = require("ffi")

local script_dir = script_path()
package.path = script_dir .. "?.lua;" .. package.path
local G = require("zoom_geometry")

local HOTKEY_NAME = "obs_zoom_to_cursor.toggle"
local TICK_MS = 16

ffi.cdef([[
typedef struct { double x; double y; } ZCPoint;
typedef struct { ZCPoint origin; ZCPoint size; } ZCRect;
void *CGEventCreate(void *source);
ZCPoint CGEventGetLocation(void *event);
uint32_t CGMainDisplayID(void);
ZCRect CGDisplayBounds(uint32_t display);
int32_t CGGetActiveDisplayList(uint32_t max, uint32_t *displays, uint32_t *count);
void *CGDisplayCreateUUIDFromDisplayID(uint32_t display);
void *CFUUIDCreateString(void *alloc, void *uuid);
bool CFStringGetCString(void *s, char *buf, long size, uint32_t encoding);
void CFRelease(void *cf);
]])

-- Each framework is loaded by its full path; resolving the bare symbols
-- through ffi.C depends on what OBS happened to link.
local CG = ffi.load("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
local CF = ffi.load("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
local CF_UTF8 = 0x08000100
-- CGDisplayCreateUUIDFromDisplayID is exported by ColorSync, not CoreGraphics.
-- Optional: without it the main display is used.
local CS_OK, CS = pcall(ffi.load,
  "/System/Library/Frameworks/ApplicationServices.framework/Frameworks/ColorSync.framework/ColorSync")

-- Settings (see script_properties).
local cfg = {
  -- Names are separated by "|" because scene names contain commas.
  sources = "Display Capture (NO PII MASK)|Screen Pixel Pipe",
  scenes = "[1080p] Screen + Side|[1080p] Screen + Side (Private)|[1080p] Screen + Side (Muted)|" ..
    "[1080p] Screen + Side (Private, No Cam)",
  zoom = 2.0,
  box_x = 0, box_y = 0, box_w = 1440, box_h = 810,
  follow = 0.18,
  anim_ms = 250,
}

local state = {
  wanted = false,     -- zoom requested on
  progress = 0,       -- 0 unzoomed .. 1 fully zoomed
  items = {},         -- touched scene items with their saved transform
  focus_u = 0.5, focus_v = 0.5,   -- smoothed view centre, normalised
  hotkey_id = obs.OBS_INVALID_HOTKEY_ID,
  ticking = false,
}

local vec = obs.vec2()
local crop_tmp = obs.obs_sceneitem_crop()

local function display_uuid_string(id)
  if not CS_OK then return nil end
  local uuid = CS.CGDisplayCreateUUIDFromDisplayID(id)
  if uuid == nil then return nil end
  local str = CF.CFUUIDCreateString(nil, uuid)
  local out
  if str ~= nil then
    local buf = ffi.new("char[64]")
    if CF.CFStringGetCString(str, buf, 64, CF_UTF8) then out = ffi.string(buf) end
    CF.CFRelease(str)
  end
  CF.CFRelease(uuid)
  return out
end

-- Display the captured source shows: the one matching a display capture's
-- display_uuid, else the main display.
-- A nested scene (Screen Pixel Pipe) shows the display capture inside it, so
-- its display is that capture's.
local function display_uuid_of(source)
  if source == nil then return nil end
  local kind = obs.obs_source_get_id(source)
  if kind == "display_capture" then
    local settings = obs.obs_source_get_settings(source)
    local uuid = obs.obs_data_get_string(settings, "display_uuid")
    obs.obs_data_release(settings)
    return uuid
  elseif kind == "scene" then
    local found
    local list = obs.obs_scene_enum_items(obs.obs_scene_from_source(source))
    for _, item in ipairs(list or {}) do
      local inner = obs.obs_sceneitem_get_source(item)
      if obs.obs_source_get_id(inner) == "display_capture" then
        found = display_uuid_of(inner)
        break
      end
    end
    obs.sceneitem_list_release(list)
    return found
  end
end

local function display_for_source(source)
  local wanted = display_uuid_of(source)
  if wanted ~= nil and wanted ~= "" then
    local ids = ffi.new("uint32_t[16]")
    local count = ffi.new("uint32_t[1]")
    if CG.CGGetActiveDisplayList(16, ids, count) == 0 then
      for i = 0, count[0] - 1 do
        local s = display_uuid_string(ids[i])
        if s ~= nil and s:upper() == wanted:upper() then
          obs.script_log(obs.LOG_INFO, "zoom: following display " .. s)
          return ids[i]
        end
      end
    end
  end
  obs.script_log(obs.LOG_INFO, "zoom: following the main display")
  return CG.CGMainDisplayID()
end

-- Cursor position as fractions of the display (0..1), top-left origin.
local function cursor_fraction(display)
  local ev = CG.CGEventCreate(nil)
  if ev == nil then return nil end
  local p = CG.CGEventGetLocation(ev)
  CF.CFRelease(ev)
  local b = CG.CGDisplayBounds(display)
  if b.size.x <= 0 or b.size.y <= 0 then return nil end
  return (p.x - b.origin.x) / b.size.x, (p.y - b.origin.y) / b.size.y
end

local function name_set(list)
  local set = {}
  for name in string.gmatch(list, "[^|]+") do
    set[(name:gsub("^%s+", ""):gsub("%s+$", ""))] = true
  end
  return set
end

-- OBS saves the collection before it shuts scripts down, so a zoom left on at
-- quit would be written out as the item's real transform. While zoomed the
-- unzoomed transform is therefore kept in the item's private settings, which
-- are saved with it, and put back on the next load.
local BASE_KEYS = { "crop_left", "crop_top", "crop_right", "crop_bottom", "pos_x", "pos_y", "scale_x", "scale_y" }

local function write_base(item, it)
  local data = obs.obs_sceneitem_get_private_settings(item)
  obs.obs_data_set_bool(data, "zoom_active", true)
  obs.obs_data_set_int(data, "zoom_crop_left", it.crop.left)
  obs.obs_data_set_int(data, "zoom_crop_top", it.crop.top)
  obs.obs_data_set_int(data, "zoom_crop_right", it.crop.right)
  obs.obs_data_set_int(data, "zoom_crop_bottom", it.crop.bottom)
  obs.obs_data_set_double(data, "zoom_pos_x", it.pos.x)
  obs.obs_data_set_double(data, "zoom_pos_y", it.pos.y)
  obs.obs_data_set_double(data, "zoom_scale_x", it.scale.x)
  obs.obs_data_set_double(data, "zoom_scale_y", it.scale.y)
  obs.obs_data_release(data)
end

local function clear_base(item)
  local data = obs.obs_sceneitem_get_private_settings(item)
  obs.obs_data_erase(data, "zoom_active")
  for _, k in ipairs(BASE_KEYS) do obs.obs_data_erase(data, "zoom_" .. k) end
  obs.obs_data_release(data)
end

local function put_transform(item, crop, pos, scale)
  crop_tmp.left, crop_tmp.top, crop_tmp.right, crop_tmp.bottom = crop.left, crop.top, crop.right, crop.bottom
  obs.obs_sceneitem_set_crop(item, crop_tmp)
  vec.x, vec.y = scale.x, scale.y
  obs.obs_sceneitem_set_scale(item, vec)
  vec.x, vec.y = pos.x, pos.y
  obs.obs_sceneitem_set_pos(item, vec)
end

-- Undo a zoom a previous session saved into the collection.
local function sweep_saved_zoom()
  local scenes = obs.obs_frontend_get_scenes()
  for _, scene_source in ipairs(scenes or {}) do
    local list = obs.obs_scene_enum_items(obs.obs_scene_from_source(scene_source))
    for _, item in ipairs(list or {}) do
      local data = obs.obs_sceneitem_get_private_settings(item)
      if obs.obs_data_get_bool(data, "zoom_active") then
        local function int(k) return obs.obs_data_get_int(data, "zoom_" .. k) end
        local function num(k) return obs.obs_data_get_double(data, "zoom_" .. k) end
        put_transform(item,
          { left = int("crop_left"), top = int("crop_top"), right = int("crop_right"), bottom = int("crop_bottom") },
          { x = num("pos_x"), y = num("pos_y") }, { x = num("scale_x"), y = num("scale_y") })
        clear_base(item)
      end
      obs.obs_data_release(data)
    end
    obs.sceneitem_list_release(list)
  end
  obs.source_list_release(scenes)
end

local function release_items()
  for _, it in ipairs(state.items) do obs.obs_sceneitem_release(it.item) end
  state.items = {}
end

local function restore_items()
  for _, it in ipairs(state.items) do
    put_transform(it.item, it.crop, it.pos, it.scale)
    clear_base(it.item)
  end
  release_items()
end

local function capture_items()
  local scene_source = obs.obs_frontend_get_current_scene()
  if scene_source == nil then return end
  if not name_set(cfg.scenes)[obs.obs_source_get_name(scene_source)] then
    obs.obs_source_release(scene_source)
    obs.script_log(obs.LOG_INFO, "zoom: scene is not in the scene list, not zooming")
    return false
  end
  local scene = obs.obs_scene_from_source(scene_source)
  local names = name_set(cfg.sources)
  local list = obs.obs_scene_enum_items(scene)
  for _, item in ipairs(list or {}) do
    local source = obs.obs_sceneitem_get_source(item)
    local name = obs.obs_source_get_name(source)
    if names[name] and obs.obs_sceneitem_visible(item) then
      if obs.obs_sceneitem_get_bounds_type(item) ~= obs.OBS_BOUNDS_NONE then
        obs.script_log(obs.LOG_WARNING, "zoom: skipping '" .. name .. "', it uses a bounding box")
      else
        local ok, display = pcall(display_for_source, source)
        if not ok then
          obs.script_log(obs.LOG_WARNING, "zoom: display lookup failed, using the main display: " .. tostring(display))
          display = CG.CGMainDisplayID()
        end
        local crop = obs.obs_sceneitem_crop()
        obs.obs_sceneitem_get_crop(item, crop)
        local pos, scale = obs.vec2(), obs.vec2()
        obs.obs_sceneitem_get_pos(item, pos)
        obs.obs_sceneitem_get_scale(item, scale)
        obs.obs_sceneitem_addref(item)
        write_base(item, { crop = crop, pos = pos, scale = scale })
        table.insert(state.items, {
          item = item, source = source,
          crop = { left = crop.left, top = crop.top, right = crop.right, bottom = crop.bottom },
          pos = { x = pos.x, y = pos.y }, scale = { x = scale.x, y = scale.y },
          display = display,
        })
      end
    end
  end
  obs.sceneitem_list_release(list)
  obs.obs_source_release(scene_source)
  return true
end

local function apply(t_progress)
  local box = { x = cfg.box_x, y = cfg.box_y, w = cfg.box_w, h = cfg.box_h }
  for _, it in ipairs(state.items) do
    local sw = obs.obs_source_get_width(it.source)
    local sh = obs.obs_source_get_height(it.source)
    if sw > 1 and sh > 1 then
      local full = {
        x = it.crop.left, y = it.crop.top,
        w = sw - it.crop.left - it.crop.right, h = sh - it.crop.top - it.crop.bottom,
      }
      local base = { x = it.pos.x, y = it.pos.y, w = full.w * it.scale.x, h = full.h * it.scale.y }
      local t = G.transform(sw, sh, full, base, box, cfg.zoom, state.focus_u, state.focus_v, t_progress)
      crop_tmp.left, crop_tmp.top = t.crop.left, t.crop.top
      crop_tmp.right, crop_tmp.bottom = t.crop.right, t.crop.bottom
      obs.obs_sceneitem_set_crop(it.item, crop_tmp)
      vec.x, vec.y = t.scale_x, t.scale_y
      obs.obs_sceneitem_set_scale(it.item, vec)
      vec.x, vec.y = t.x, t.y
      obs.obs_sceneitem_set_pos(it.item, vec)
    end
  end
end

local function stop_ticking()
  if state.ticking then
    obs.timer_remove(state.tick)
    state.ticking = false
  end
end

function state.tick()
  local step = TICK_MS / math.max(cfg.anim_ms, 1)
  if state.wanted then
    state.progress = math.min(1, state.progress + step)
  else
    state.progress = math.max(0, state.progress - step)
  end
  -- Smoothstep so the zoom eases in and out rather than moving linearly.
  local p = state.progress
  local eased = p * p * (3 - 2 * p)

  local first = state.items[1]
  if first ~= nil then
    local u, v = cursor_fraction(first.display)
    if u ~= nil then
      state.focus_u = state.focus_u + (u - state.focus_u) * cfg.follow
      state.focus_v = state.focus_v + (v - state.focus_v) * cfg.follow
    end
  end
  apply(eased)

  if not state.wanted and state.progress <= 0 then
    restore_items()
    stop_ticking()
  end
end

local function start_ticking()
  if not state.ticking then
    obs.timer_add(state.tick, TICK_MS)
    state.ticking = true
  end
end

local function set_zoom(on)
  if on then
    local in_list = true
    if #state.items == 0 then in_list = capture_items() end
    if #state.items == 0 then
      if in_list then
        obs.script_log(obs.LOG_INFO, "zoom: no screen capture from the source list in this scene")
      end
      return
    end
    local u, v = cursor_fraction(state.items[1].display)
    if u ~= nil then state.focus_u, state.focus_v = u, v end
    state.wanted = true
    start_ticking()
  else
    state.wanted = false
    if #state.items == 0 then stop_ticking() end
  end
end

local function toggle(pressed)
  if pressed then set_zoom(not state.wanted) end
end

local function on_frontend_event(event)
  if event == obs.OBS_FRONTEND_EVENT_SCENE_CHANGED and #state.items > 0 then
    -- Put the old scene's items back, then follow the zoom into the new scene.
    local was_on = state.wanted
    restore_items()
    state.progress = 0
    stop_ticking()
    state.wanted = false
    if was_on then set_zoom(true) end
  elseif event == obs.OBS_FRONTEND_EVENT_SCENE_COLLECTION_CHANGING then
    state.wanted = false
    state.progress = 0
    stop_ticking()
    restore_items()
  elseif event == obs.OBS_FRONTEND_EVENT_FINISHED_LOADING then
    sweep_saved_zoom()
  elseif event == obs.OBS_FRONTEND_EVENT_EXIT or event == obs.OBS_FRONTEND_EVENT_SCRIPTING_SHUTDOWN then
    stop_ticking()
    restore_items()
  end
end

function script_description()
  return "Toggle a 2x zoom on the screen capture that follows the cursor and stays inside the screen box. " ..
    "Bind or trigger the hotkey '" .. HOTKEY_NAME .. "' (Settings > Hotkeys: Zoom to cursor: toggle)."
end

function script_properties()
  local p = obs.obs_properties_create()
  obs.obs_properties_add_text(p, "sources", "Screen sources (separated by |)", obs.OBS_TEXT_DEFAULT)
  obs.obs_properties_add_text(p, "scenes", "Scenes where zoom works (separated by |)", obs.OBS_TEXT_DEFAULT)
  obs.obs_properties_add_float_slider(p, "zoom", "Zoom", 1.25, 4, 0.25)
  obs.obs_properties_add_int(p, "box_x", "Box left (canvas px)", 0, 7680, 1)
  obs.obs_properties_add_int(p, "box_y", "Box top (canvas px)", 0, 4320, 1)
  obs.obs_properties_add_int(p, "box_w", "Box width", 16, 7680, 1)
  obs.obs_properties_add_int(p, "box_h", "Box height", 16, 4320, 1)
  obs.obs_properties_add_float_slider(p, "follow", "Follow smoothing (higher is snappier)", 0.02, 1, 0.01)
  obs.obs_properties_add_int(p, "anim_ms", "Zoom in/out time (ms)", 0, 2000, 10)
  return p
end

function script_defaults(settings)
  obs.obs_data_set_default_string(settings, "sources", cfg.sources)
  obs.obs_data_set_default_string(settings, "scenes", cfg.scenes)
  obs.obs_data_set_default_double(settings, "zoom", cfg.zoom)
  obs.obs_data_set_default_int(settings, "box_x", cfg.box_x)
  obs.obs_data_set_default_int(settings, "box_y", cfg.box_y)
  obs.obs_data_set_default_int(settings, "box_w", cfg.box_w)
  obs.obs_data_set_default_int(settings, "box_h", cfg.box_h)
  obs.obs_data_set_default_double(settings, "follow", cfg.follow)
  obs.obs_data_set_default_int(settings, "anim_ms", cfg.anim_ms)
end

function script_update(settings)
  cfg.sources = obs.obs_data_get_string(settings, "sources")
  cfg.scenes = obs.obs_data_get_string(settings, "scenes")
  cfg.zoom = obs.obs_data_get_double(settings, "zoom")
  cfg.box_x = obs.obs_data_get_int(settings, "box_x")
  cfg.box_y = obs.obs_data_get_int(settings, "box_y")
  cfg.box_w = obs.obs_data_get_int(settings, "box_w")
  cfg.box_h = obs.obs_data_get_int(settings, "box_h")
  cfg.follow = obs.obs_data_get_double(settings, "follow")
  cfg.anim_ms = obs.obs_data_get_int(settings, "anim_ms")
end

function script_load(settings)
  state.hotkey_id = obs.obs_hotkey_register_frontend(HOTKEY_NAME, "Zoom to cursor: toggle", toggle)
  local saved = obs.obs_data_get_array(settings, "hotkey")
  obs.obs_hotkey_load(state.hotkey_id, saved)
  obs.obs_data_array_release(saved)
  obs.obs_frontend_add_event_callback(on_frontend_event)
  sweep_saved_zoom()
  obs.script_log(obs.LOG_INFO, "zoom: loaded, hotkey " .. HOTKEY_NAME)
end

function script_save(settings)
  local saved = obs.obs_hotkey_save(state.hotkey_id)
  obs.obs_data_set_array(settings, "hotkey", saved)
  obs.obs_data_array_release(saved)
end

function script_unload()
  stop_ticking()
  restore_items()
  obs.obs_frontend_remove_event_callback(on_frontend_event)
end
