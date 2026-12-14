-- Pure geometry for zoom-to-cursor; no OBS calls so it runs under plain Lua.
local M = {}

local function lerp(a, b, t) return a + (b - a) * t end

local function clamp(v, lo, hi)
  if v < lo then return lo end
  if v > hi then return hi end
  return v
end

local function round(v) return math.floor(v + 0.5) end

-- Source-pixel rectangle to show at full zoom, centred on the cursor and
-- shifted back inside the visible source area `full` so no edge is exposed.
-- The region keeps the aspect ratio of `box`, so it fills the box undistorted.
function M.target_region(full, box, zoom, u, v)
  local rw = full.w / zoom
  local rh = rw * box.h / box.w
  if rh > full.h then
    rh = full.h
    rw = rh * box.w / box.h
  end
  local cx = full.x + clamp(u, 0, 1) * full.w
  local cy = full.y + clamp(v, 0, 1) * full.h
  return {
    x = clamp(cx - rw / 2, full.x, full.x + full.w - rw),
    y = clamp(cy - rh / 2, full.y, full.y + full.h - rh),
    w = rw,
    h = rh,
  }
end

-- Scene-item transform for animation progress t in [0, 1] (0 = unzoomed,
-- 1 = fully zoomed). `base` is the item's unzoomed canvas rectangle and `full`
-- the source rectangle it shows. The source region and the canvas rectangle
-- are blended together, so t = 0 reproduces `base` exactly and t = 1 fills
-- `box` exactly, with the rendered rectangle never leaving the rectangle that bounds both.
function M.transform(src_w, src_h, full, base, box, zoom, u, v, t)
  local target = M.target_region(full, box, zoom, u, v)
  local rx = lerp(full.x, target.x, t)
  local ry = lerp(full.y, target.y, t)
  local rw = lerp(full.w, target.w, t)
  local rh = lerp(full.h, target.h, t)

  local left = clamp(round(rx), 0, src_w - 1)
  local top = clamp(round(ry), 0, src_h - 1)
  local right = clamp(src_w - round(rx + rw), 0, src_w - left - 1)
  local bottom = clamp(src_h - round(ry + rh), 0, src_h - top - 1)

  local out_x = lerp(base.x, box.x, t)
  local out_y = lerp(base.y, box.y, t)
  local out_w = lerp(base.w, box.w, t)
  local out_h = lerp(base.h, box.h, t)

  return {
    crop = { left = left, top = top, right = right, bottom = bottom },
    scale_x = out_w / (src_w - left - right),
    scale_y = out_h / (src_h - top - bottom),
    x = out_x,
    y = out_y,
  }
end

return M
