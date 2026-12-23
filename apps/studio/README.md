# Future Studio 0.9: Photo, Vector, Cut, PDF, Layout, Sound, Motion and Design

Future Photo is Future OS's own layered photo and picture editor (`future-photo`). It is the first app of
Future Studio, the creative suite. GIMP, Krita and darktable stay installed for advanced work.

## What it does
- **Layers:** add, duplicate, delete, reorder, rename, hide, merge down and flatten. Each layer has an
  opacity and one of 12 blend modes: Normal, Multiply, Screen, Overlay, Darken, Lighten, Colour Dodge,
  Colour Burn, Hard Light, Soft Light, Difference and Add.
- **Tools:** Move (V), Rectangle and Ellipse select (M), Lasso (L), Magic wand (W), Crop (C), Brush (B),
  Eraser (E), Clone stamp (S, Alt+click the source), Paint bucket (G, Shift fills every matching pixel),
  Gradient, Text (T), Rectangle shape (U), Eyedropper (I), Hand (H or Space) and Zoom (Z).
  Brushes have size ([ and ]), hardness and opacity. Selections combine: Shift adds, Alt subtracts, both intersect.
- **Select menu:** All, Deselect (Ctrl+D), Inverse (Ctrl+Shift+I), Select Layer Content, Grow and Shrink.
- **Edit menu:** Cut, Copy, Copy Merged, Paste as New Layer, Clear, Fill, Stroke Selection, undo and redo (40 steps)
  with a History panel you can click to step back.
- **Adjustments** (live preview): Brightness/Contrast (Ctrl+M), Hue/Saturation (Ctrl+U), Colour Balance, Vibrance,
  Posterize, Threshold, Auto Contrast, Black and White, Sepia and Invert. They work inside the selection only when
  there is one.
- **Filters:** Gaussian Blur, Sharpen, Reduce Noise, Add Noise, Pixelate, Vignette, Emboss and Find Edges.
- **Image:** Image Size, Canvas Size, Crop to Selection, rotate and flip.
- **Files:** its own **.myphoto** (keeps layers) and **OpenRaster .ora**, which GIMP, Krita and MyPaint open with
  layers intact. Opens PNG, JPEG, WebP, BMP, GIF, TIFF and SVG; exports PNG, JPEG, WebP, BMP and TIFF. Drop a
  picture on the canvas to add it as a layer.

## New in 0.7: masks, adjustment layers, smart selection, healing
- Layer masks (◧ in the Layers panel or Layer > Layer Mask): paint black to hide, white to show, grey to half-show;
  turn off, invert, apply or delete. Masks move and resize with their layer.
- Adjustment layers (◐): Levels, Curves, Exposure, Hue/Saturation, Brightness/Contrast, Colour Balance, Vibrance,
  Photo Filter, Black and White and more change everything below without touching its pixels. Double-click to
  change the settings any time; paint on their mask to limit where they apply.
- Select > Subject finds the main subject; the Quick selection tool (Shift+W) grows a selection to the edges of
  what you paint over (Alt takes away); Select > Smooth Edges.
- Layer > Remove Background hides the background with a mask you can touch up.
- Spot healing brush (J) removes spots, scratches and wires; Healing brush (Shift+J) copies texture from an
  Alt-clicked source and blends it into the colour and light where you paint; Edit > Content-Aware Fill (Shift+F5)
  fills a selection from its surroundings.
- New adjustments: Levels, Curves, Exposure, Photo Filter.
- Uses OpenCV for Select Subject, Quick selection and healing (simpler built-in fallbacks if it is missing).

![Future Photo layers](screenshot-photo-layers.png)

## .myphoto format
A ZIP archive: `mimetype` (application/x-future-myphoto, stored first), `meta.json`, `stack.json`
(layers bottom to top with name, opacity, visibility and blend mode), `layers/<n>.png` and a flattened `preview.png`.
Loading refuses member paths that leave the archive and pictures larger than 20000 × 20000.

## Not yet
RAW photo developing (darktable does that), editable text after placing, generative fill,
and PSD files.

# Future Vector

Future Vector (`future-vector`) is the illustration app: logos, icons, posters and diagrams. Drawings are saved as
plain **SVG**, so browsers, Inkscape and other design apps open them directly.

## What it does
- **Tools:** Selection (V) with 8 resize handles and a rotate handle (Shift keeps proportions or snaps to 15°),
  Direct selection (A) to drag the points and curve handles of a path, Pen (P: click for corners, drag for curves,
  click the first point to close), Pencil (N, smoothed freehand), Rectangle, Rounded rectangle, Ellipse, Polygon,
  Star, Line, Text (T), Eyedropper (I), Hand (H or Space) and Zoom.
- **Appearance panel:** fill and stroke colour (or none), stroke width and opacity. **Gradient…** gives shapes, text
  and outlines a linear (any angle) or radial gradient of two or three colours, with a live preview. It starts
  from the current colour fading to a lighter shade of it, and **Lighter shade** sets that again in one click. **Objects panel:** every
  object, top first; click to select, double-click to rename.
- **Object menu:** Group and Ungroup, Bring to Front / Forward / Backward / Send to Back, Rotate, Flip, align
  left/centre/right/top/middle/bottom and distribute (one object aligns to the artboard), Create Outlines (text to
  paths) and Outline Stroke.
- **Path menu:** Unite, Minus Front, Intersect, Exclude and Simplify.
- **Edit:** undo and redo (60 steps), cut, copy, paste, duplicate, arrow keys nudge (Shift = 10 px).
- **Files:** opens and saves SVG (paths, rectangles, circles, polygons, lines, text, groups, embedded pictures,
  transforms, arcs, and linear and radial gradients with stop opacity), places PNG/JPEG pictures, exports PNG at any scale and PDF at the artboard size.
  Artboard presets: A4, Letter, logo, Full HD, social post, business card and icon.
- **Safety:** SVG files that declare entities are refused, files over 50 MB are refused, and links to outside
  files or web addresses are ignored (only embedded pictures load).

## Not yet
Multiple artboards, symbols, text on a path, and
AI/EPS/CDR files.

# Future Cut

Future Cut (`future-cut`) is the video editor: home videos, school projects, social clips and slideshows.

## What it does
- **Media bin:** import videos, pictures and music (or drag them in from the file manager). Double-click or drag
  an item onto the timeline.
- **Timeline:** three picture tracks (V1 at the bottom, V2 and V3 on top of it) and two sound tracks. Drag clips
  to move them, drag their ends to trim, and they snap to the playhead and to each other. Clips on one track never
  overlap. Ctrl+scroll or the slider zooms.
- **Editing:** Split at the playhead (S), Delete, Delete and close the gap (Shift+Del), Duplicate, Mute (M), and undo
  and redo (100 steps).
- **Titles (T):** text on its own track with size, colour, position (centre, lower third, top) and an optional dark
  band; titles fade in and out.
- **Clip panel:** start, length, source start, fade in and fade out for every clip, and volume and mute for sound.
- **Preview:** scrub with the ruler or the arrow keys to see any frame. Space plays with sound (a quick preview copy
  is prepared first).
- **Export (Ctrl+E):** MP4 (H.264 + AAC), WebM (VP9 + Opus) or MOV, at project size, half size or 720p, in three
  quality levels, with a progress bar and Cancel. Project sizes: 1080p, 720p, 4K, vertical phone and square;
  24 to 60 frames a second.
- **Projects (.mycut):** a small JSON file that points to the media (paths beside the project are stored relative to
  it, so a folder can be moved). Missing files are listed when a project opens.

## How it works
Exporting turns the timeline into one ffmpeg filter graph: each clip is scaled to fit, given its fades and placed at
its time over a black background, track by track, and all sound is mixed. ffmpeg runs with an argument list, never
through a shell. The preview pictures use the same title drawing as the export.

## Not yet
Transitions between two clips other than fades, speed changes, colour correction, keyframes, more than five
tracks, and audio waveforms on the timeline.

# Future PDF

Read, mark up, sign, fill in and rearrange PDF files (`future-pdf`, `future_studio/pdf.py`, engine in
`future_studio/pdfcore.py`). Built on QtPdf for showing pages, pypdf for the file and reportlab for drawn text.

![Future PDF](screenshot-pdf-saved.png)

## What it does
- Pages with thumbnails, fit width, zoom (Ctrl+wheel), find text with page results.
- Highlight and sticky notes, saved as real PDF annotations that other PDF apps can edit or remove.
- Edit text: click a line of the page's own text and change it; the old words are removed and the new ones are
  written in the closest standard font (Sans, Serif or Mono, bold/italic kept) at the same size and colour.
- Redact: everything under the box (text and picture pixels) is removed from the file when you save, with an
  optional black or white box and words on it. Checked by tests: the old words can't be found or copied.
- Add text, freehand drawing, pictures, signatures (draw or type). Marks stay movable until you save.
- Make scanned pages searchable: OCR with ocrmypdf/Tesseract (falls back to PyMuPDF + Tesseract), so scans can
  be searched, copied and edited. Offered automatically when a PDF looks scanned.
- Print (Ctrl+P) with page range, plus page to PNG.
- Pages: rotate, move, delete, extract to a new PDF, split into files, combine PDFs (also by drag and drop).
- Fill in PDF forms (text, tick boxes, lists), optionally locked in (flattened).
- Password protection (AES-256) and removal, make file smaller, pictures/scans to PDF, document title and author.
- Undo for every step. Saving writes to a temporary file first, so a failed save never damages the original.

PyMuPDF is AGPL-3.0, so Future PDF as shipped is covered by AGPL-3.0 as well as GPL-3.0.

## Not yet
- Edited text uses a standard font close to the original, not the document's own embedded font.
- Editing whole paragraphs that reflow (each line is edited on its own).
- Certified (cryptographic) digital signatures; the Sign tool adds a picture of your signature.

# Future Layout

Page layout for brochures, magazines, flyers, posters and business cards (`future-layout`,
`future_studio/layout.py`, model and renderer in `future_studio/layoutdoc.py`). Saves `.mylayout` (ZIP: `mimetype`,
`layout.json`, `stories/*.html`, `media/*`).

![Future Layout](screenshot-layout.png)

## What it does
- Templates: flyer, tri-fold brochure, magazine (facing pages), poster, business card, blank. Page setup for size,
  margins, columns, gutter, bleed and facing pages.
- Frames: text, picture (fill, fit or stretch), rectangle, ellipse, line. Move, resize, rotate, opacity, fill and
  outline, rounded corners, snapping to margins and column guides, duplicate, bring forward/send back.
- Stories: text lives in stories that flow from frame to frame and column to column through linked frames. A red
  marker shows text that doesn't fit; Layout > Flow text onto new pages adds pages and frames until it all fits.
- Paragraph styles (Body, Title, Headings, Intro, Quote, Caption, Footer, or your own): change a style once and every
  paragraph using it follows. Import text from .txt, .html or Future Write's .mydoc.
- Master pages for things on every page, with automatic page numbers.
- Preview mode hides guides and trims to the page. Undo/redo for every step.
- Export PDF for print (bleed, crop marks, TrimBox/BleedBox set) or for screen, any page range; pages to PNG.

## Not yet
- Text wrap around pictures, tables, and CMYK colour (PDFs are RGB).
- Character styles inside a paragraph (Ctrl+B and Ctrl+I work on words in the story editor, but there are no named
  character styles yet).

# Future Sound

Record, edit and mix sound on tracks: podcasts, voice-overs, music (`future-sound`, `future_studio/sound.py`,
engine in `future_studio/audiocore.py`). Saves `.mysound` (ZIP: `mimetype`, `session.json`, `media/*.flac`).
Opens anything ffmpeg can read, including the sound from videos.

![Future Sound](screenshot-sound.png)

## What it does
- Tracks with volume, pan, mute and solo; clips you drag by their top bar (also between tracks), trim at the edges,
  fade with the corner handles, split (S), duplicate, and give their own volume. Snapping to clips, markers and the
  playhead.
- Select across one or more tracks by dragging in the waveform; cut, copy, paste (later clips move to make room),
  delete with the gap closed, insert silence, remove silent gaps (for speech), markers (M).
- Record from the microphone onto the current track while hearing the others; it never records over existing sound.
- Effects on the selection, each with Preview: amplify, normalise, even out loudness, fades, silence, reverse,
  invert, mono, swap channels, 5-band equaliser with presets and a live curve, low/high cut, compressor, noise
  gate, noise reduction (learn the noise, then reduce it), echo, reverb, change pitch, change speed keeping pitch.
- Effects never change the original recording: edited parts become new sound, so undo always works.
- Level meters, frequency analysis, mix all tracks into one track.
- Export the mix or the selection to WAV, FLAC, MP3, Ogg, Opus or AAC, with optional loudness levelling
  (speech or music) and a soft limiter so nothing clips.

## Not yet
- Effects are applied when you press Apply, not live on a track (no real-time effect racks or automation lanes).
- No MIDI or instruments; no surround sound.
- Playback and recording use the system's default speakers and microphone (change them in the system sound settings).

# Future Motion

Animated titles and motion graphics (`future-motion`, `future_studio/motion.py`, model in
`future_studio/motiondoc.py`). Saves `.mymotion` (ZIP: `mimetype`, `motion.json`, `media/<key>` pictures).

![Future Motion](screenshot-motion.png)

## What it does
- Start from a template: title card, lower third (transparent), logo reveal, countdown, square social post, or blank.
- Layers: text, rectangle, ellipse, star, picture and solid colour, with gradient fill, outline, rounded corners
  and drop shadow.
- Keyframes for position, scale, rotation, opacity, reveal (typewriter for text, wipe for shapes) and blur, with
  easing (linear, ease in/out, overshoot, bounce, hold). Turn on a property's ◆ and every later change makes a key.
- One-click animations: fade, slide, rise, drop, pop, spin, typewriter, wipe, focus-in blur, pulse, and fade /
  slide / shrink out. In and out animations sit side by side on the same layer.
- Drag layers on the canvas (snaps to the centre, shows safe areas and the motion path); on the timeline drag a bar
  to move it in time, its ends to trim it, and diamonds to retime keys (Delete removes one).
- Export MP4 (H.264), WebM with transparency (VP9), QuickTime ProRes 4444 with transparency, animated GIF or a PNG
  sequence. Transparent exports drop straight into Future Cut as overlays.

## Not yet
- No 3D layers, particles, motion tracking or expressions; no audio track (add music in Future Cut).
- Effects are blur only; no masks between layers or blend modes yet.

# Future Design

Screens for apps and websites, reusable components and clickable prototypes (`future-design`,
`future_studio/design.py`, model in `future_studio/designdoc.py`). Saves `.mydesign` (ZIP: `mimetype`,
`design.json`, `media/<key>` pictures).

![Future Design](screenshot-design.png)

## What it does
- Start from a phone app (sign-in, home and details screens already linked), a 2-page website, or a blank phone or
  desktop. Screen sizes for phones, tablets, laptops, desktops, web pages and watches.
- Rectangles, ellipses, text boxes (wrapping, alignment), lines and pictures (cover / contain / stretch), with fill,
  gradient, outline, rounded corners, opacity and drop shadow. Snap to an 8 px grid and the screen's edges and centre.
- Arrange: front/back, align, spread out, lock, hide, nudge with the arrow keys, Alt+drag to copy.
- Components: select parts and press ◆. Change the main copy and every copy follows; each copy can have its own text;
  detach a copy to edit it on its own.
- Prototype: give anything "On click go to" a screen (or "Back"), with Instant, Dissolve, Slide or Push animation,
  or drag the blue → handle onto a screen. Links set inside a component work in every copy. Preview (Ctrl+Enter)
  lets you click through it; clicking elsewhere flashes what is clickable.
- Export screens as PNG at 1×, 2× or 3×, SVG for the web, or one PDF with a page per screen.

## Not yet
- No auto layout (stacks that grow with their content), constraints for resizing, or variants of a component.
- No shared online links or comments, no hand-off code (CSS/Swift) and no scrolling areas inside the preview.

## Tests
    QT_QPA_PLATFORM=offscreen python3 -m pytest tests     # 62 tests (Photo, Vector, Cut, PDF, Layout, Sound, Motion, Design; Cut, Sound and Motion export need ffmpeg)
