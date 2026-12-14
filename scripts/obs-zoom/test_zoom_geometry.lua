-- Run: lua scripts/obs-zoom/test_zoom_geometry.lua
-- Intent: the zoomed picture must always fill the 1440x810 screen box and
-- never expose anything outside the captured screen, whatever the cursor does.
package.path = arg[0]:gsub("[^/]*$", "") .. "?.lua;" .. package.path
local G = require("zoom_geometry")

local failures = 0
local function check(cond, msg)
  if not cond then failures = failures + 1; print("FAIL: " .. msg) end
end

local function rendered(t, src_w, src_h)
  local vw = src_w - t.crop.left - t.crop.right
  local vh = src_h - t.crop.top - t.crop.bottom
  return t.x, t.y, t.x + vw * t.scale_x, t.y + vh * t.scale_y
end

-- 3840x2160 screen shown at 0.375 scale in the top-left 1440x810 box,
-- the layout of [1080p] Screen + Side.
local src_w, src_h = 3840, 2160
local full = { x = 0, y = 0, w = src_w, h = src_h }
local base = { x = 0, y = 0, w = 1440, h = 810 }
local box = { x = 0, y = 0, w = 1440, h = 810 }

-- Corners, edges and beyond-the-edge cursors (clamped by the caller too).
local cursor = { 0, 0.001, 0.5, 0.999, 1, -0.2, 1.3 }
for _, u in ipairs(cursor) do
  for _, v in ipairs(cursor) do
    local t = G.transform(src_w, src_h, full, base, box, 2, u, v, 1)
    local x0, y0, x1, y1 = rendered(t, src_w, src_h)
    check(math.abs(x0 - 0) < 1e-6 and math.abs(y0 - 0) < 1e-6, "origin at box for " .. u .. "," .. v)
    check(math.abs(x1 - 1440) < 1e-6 and math.abs(y1 - 810) < 1e-6, "fills box for " .. u .. "," .. v)
    local vw = src_w - t.crop.left - t.crop.right
    check(t.crop.left >= 0 and t.crop.top >= 0 and t.crop.right >= 0 and t.crop.bottom >= 0, "no negative crop")
    check(math.abs(vw - src_w / 2) <= 1, "2x zoom shows half the width, got " .. vw)
  end
end

-- Cursor in the top-left corner shows the top-left quarter of the screen.
local tl = G.transform(src_w, src_h, full, base, box, 2, 0, 0, 1)
check(tl.crop.left == 0 and tl.crop.top == 0, "top-left crop starts at the origin")
check(tl.crop.right == 1920 and tl.crop.bottom == 1080, "top-left crop keeps the top-left quarter")
local br = G.transform(src_w, src_h, full, base, box, 2, 1, 1, 1)
check(br.crop.left == 1920 and br.crop.top == 1080 and br.crop.right == 0 and br.crop.bottom == 0,
  "bottom-right crop keeps the bottom-right quarter")

-- t = 0 is the unzoomed item exactly.
local id = G.transform(src_w, src_h, full, base, box, 2, 0.3, 0.7, 0)
check(id.crop.left == 0 and id.crop.top == 0 and id.crop.right == 0 and id.crop.bottom == 0, "t=0 has no crop")
check(math.abs(id.scale_x - 0.375) < 1e-9 and math.abs(id.scale_y - 0.375) < 1e-9, "t=0 keeps scale 0.375")

-- A 3456x2234 built-in display (not 16:9): zoomed picture still fills the box.
local w2, h2 = 3456, 2234
local full2 = { x = 0, y = 0, w = w2, h = h2 }
local base2 = { x = 0, y = 0, w = w2 * 0.375, h = h2 * 0.375 }
for _, u in ipairs(cursor) do
  for _, v in ipairs(cursor) do
    for _, t in ipairs({ 0.25, 0.5, 1 }) do
      local r = G.transform(w2, h2, full2, base2, box, 2, u, v, t)
      local x0, y0, x1, y1 = rendered(r, w2, h2)
      check(x0 >= -1e-6 and y0 >= -1e-6, "stays at or after the origin")
      check(x1 <= math.max(base2.w, box.w) + 1e-6 and y1 <= math.max(base2.h, box.h) + 1e-6, "never past base or box")
      if t == 1 then
        check(math.abs(x1 - 1440) < 1e-6 and math.abs(y1 - 810) < 1e-6, "built-in display fills box")
      end
    end
  end
end

if failures > 0 then os.exit(1) end
print("ok")
