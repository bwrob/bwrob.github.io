---
description: >-
  Generate, optimize, and integrate blog post cover images (cover.webp).
  Use this skill when creating, generating, or updating a blog post cover image
  or visual asset according to the visual style guide.
name: generate-post-image
---

# Post Image Generator

This skill defines the technical and procedural workflow for generating, optimizing,
and embedding blog post cover images (`cover.webp`) on [bwrob.dev](https://bwrob.dev).

For all visual aesthetics, art direction, color schemes, and motif guidelines, consult
the **[Style Guide](./references/style-guide.md)**.

## Technical Specifications & Rules

- **Destination File Path**: Must **always** be placed directly inside the post folder:
  `posts/<post-slug>/cover.webp`. Never place covers in `branding/` or other shared
  directories.

- **Dimensions & Format**: **900 × 600** pixels (3:2 horizontal aspect ratio), WebP
  format optimized at quality ~85 (target file size: 20–60 KB).

- **Frontmatter Configuration**: `posts/<post-slug>/index.qmd` must declare:

  ```yaml
  image: cover.webp
  ```

- **In-Post Display Embed**: Embed the cover at the top of the post body right after
  frontmatter at 98% width with descriptive alt text. `rumdl` MD045 requires alt text,
  while `css/styles.css` hides `<figcaption>` on covers:

  ```markdown
  ![Descriptive cover alt text](cover.webp){width="98%" fig-align="center" .nolightbox}
  ```

> [!NOTE]
> **Lifecycle Timing**: Invoke this skill at the final stage of post authoring—after
> post content is complete, finalized, and undrafted. This replaces the initial
> placeholder `cover.webp` created by `create-post-stub`.

## Procedural Workflow

```mermaid
flowchart TD
    A["1. Inspect Post Context<br/>(Read index.qmd)"] --> B["2. Consult Style Guide<br/>(references/style-guide.md)"]
    B --> C["3. Formulate Prompt<br/>(Subject + Style + Negative Constraints)"]
    C --> D["4. Generate Cover Image<br/>(Aspect ratio 3:2)"]
    D --> E["5. Resize & Optimize<br/>(Convert to 900x600 WebP)"]
    E --> F["6. Update Post Integration<br/>(Frontmatter + top embed)"]
    F --> G["7. Check & Remediate<br/>(Check size & inpaint if needed)"]
```

### 1. Inspect Post Context

Read `posts/<post-slug>/index.qmd`:

- Note the title, description, single category, and core technical theme.
- Identify the central technology, library, framework, or architectural pattern
  discussed.

### 2. Consult the Visual Style Guide

Review **[Style Guide](./references/style-guide.md)** for art direction:

- Choose the composition type (modular system, terminal pane, node graph, or geometric
  field).
- Check technology motif recommendations (for example Polars low-poly bear, Marimo moss
  sphere, or Python ribbons).
- Choose the background and accent color palette.
- Note required negative constraints.

### 3. Construct the Prompt

Assemble the prompt components:

1. **Technical Subject**: Clear description of the subject or system architecture.
2. **Visual Style**: Aesthetic descriptors from the Style Guide (for example matte
   finish, hairline borders, soft ambient depth).
3. **Color Palette**: Background base (`#222738` to `#262b3d`) and accent colors.
4. **Negative Constraints**: Standard wordless and clean-render constraints
   (`wordless, no text, no words, no title, no letters, no neon bloom, no cartoon characters`).

*(See [Style Guide](./references/style-guide.md) for full example prompt formulations).*

### 4. Execute Image Generation

Generate the image using your available image-generation tool or `image-generator`
subagent:

- **Prompt**: Your formulated prompt.
- **Name**: Descriptive snake_case identifier (for example, `polars_lazy_execution_cover`).
- **Aspect ratio**: `3:2` (matches the site standard landscape ratio).

### 5. Resize and Optimize Image

The generator writes images to the artifact directory as `.png` or `.jpg`. Resize and
convert the generated image to an optimized 900×600 WebP at `posts/<post-slug>/cover.webp`
using the repository CLI tool:

```bash
cp "<artifact_image_path>" "posts/<post-slug>/cover.png"
uv run poe optimize-image --cover "posts/<post-slug>/cover.png"
```

### 6. Update Post Frontmatter & Embed

Check that `posts/<post-slug>/index.qmd` includes the cover in the frontmatter and
embeds it at the top of the body:

```yaml
---
title: "Your Post Title"
description: "Your Post Description"
categories: [Dev Env]
image: cover.webp
---

![Descriptive cover alt text](cover.webp){width="98%" fig-align="center" .nolightbox}
```

### 7. Check & Remediate

1. **Check Technical File Properties**:
   Check that the output is 900×600 and lightweight (~20–60 KB):

   ```bash
   file posts/<post-slug>/cover.webp
   ls -lh posts/<post-slug>/cover.webp
   ```

2. **Inspect Visual Output**:
   Check that the image rendered cleanly and is completely wordless/text-free.

3. **Remediate Accidental Text (Inpainting)**: If the generation contains faint unwanted
   text or artifact labels, inpaint them cleanly using OpenCV Telea and Pillow:

   ```bash
   uv run --with opencv-python --with pillow python -c "
   import cv2, numpy as np
   from PIL import Image
   img = cv2.imread('posts/<post-slug>/cover.webp')
   mask = np.zeros(img.shape[:2], dtype=np.uint8)
   mask[y1:y2, x1:x2] = 255
   inpainted = cv2.inpaint(img, mask, 3, cv2.INPAINT_TELEA)
   rgb = cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB)
   Image.fromarray(rgb).save(
       'posts/<post-slug>/cover.webp', 'WEBP', quality=85, method=6
   )
   "
   ```

> [!NOTE]
> **Quarto Live Preview**: A running `quarto preview` server hot-reloads the updated
> cover image automatically without a manual re-render.
