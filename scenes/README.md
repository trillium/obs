# OBS Scene Collections

- `Untitled.json` — Primary scene collection (used on streaming desktop)
- `macbook-pro-scenes.json` — Scene collection from MacBook Pro, includes blur scene variants

## Blur Scenes (from macbook-pro-scenes)

The blur effect works by downscaling a display capture to a tiny resolution (160x90 or 320x180) via OBS's built-in Scale/Aspect Ratio filter with "point" sampling, then scaling the source up 6x-12x in the scene. No plugins required.

### Note: Dynamic Mask

The `Display Capture LEFT BLUR` source uses an Image Mask/Blend filter that references a PNG file (`left_mask.png`). This mask is **dynamically generated/updated at runtime** — it is not a static asset. On the MacBook Pro it lives at `~/Downloads/left_mask.png`. When porting to another machine, ensure whatever generates the mask is also set up and the path in the OBS filter config is updated to match.

## StreamElements Overlay Token

The `OverlayStreamelements_new` browser source loads
`https://streamelements.com/overlay/<overlay id>/<overlay token>`. The token is
the channel's Overlay Token, which StreamElements says not to publish, so git
stores it as `STREAMELEMENTS_OVERLAY_TOKEN`. In any clone where OBS saves into
`scenes/`, run once:

```bash
scripts/scene-token install
```

From then on the scene files OBS reads keep the real token, git stores the
placeholder, and a checkout or pull puts the last token this clone saw back. A
clone that never ran it, or never saw a token, checks out the placeholder URL:
the overlay source shows nothing until you paste the overlay URL from the
StreamElements dashboard into OBS. `scripts/scene-token check`
fails if a staged file still holds a token; after installing in a clone that
already staged one, `git add --renormalize scenes` stages it again without the
token. `scripts/test-scene-token` tests the filter.
