# Lessons Learned & API Insights

## Google GenAI Interactions API (`client.interactions.create`)

### 1. Image Model Resolution Limits & 404 "Requested entity was not found"
* **`gemini-3.1-flash-lite-image` (Nano Banana 2 Lite)**:
  * **Supported resolutions**: Standard `1K` (or 512px / omitted `image_size`).
  * **Unsupported resolutions**: `2K` and `4K`.
  * **Gotcha**: Passing `image_size: "4K"` or `image_size: "2K"` in `response_format` when targeting `gemini-3.1-flash-lite-image` causes Google GenAI's API to return:
    ```
    404 - {'error': {'message': 'Requested entity was not found.', 'code': 'not_found'}}
    ```
    This error occurs not because the model itself is missing, but because the requested resolution entity/tier does not exist for the lite model family.
  * **Fix/Rule**: Always negotiate resolution based on model capability (`resolve_model_image_size`). For lite models, clamp `image_size` to `"1K"` or omit `image_size`.

* **`gemini-3.1-flash-image` (Nano Banana 2) & `gemini-3-pro-image` (Nano Banana Pro)**:
  * Fully support high-resolution generation with `image_size: "1K"`, `"2K"`, and `"4K"`.

---

### 2. Structured JSON Output (`response_format`)
* **NEVER** use `{"type": "json"}` in `response_format` (throws `400 Bad Request`).
* Always configure `type: "text"` with `mime_type: "application/json"`:
  ```python
  response_format={
      "type": "text",
      "mime_type": "application/json",
  }
  ```

---

### 3. Multi-Turn Image Conditioning & Color Drift Prevention
* **Lossy Chroma Subsampling Degradation**:
  * When chaining multi-turn image edits (e.g. progressive wardrobe styling), re-encoding reference images with lossy formats (like standard lossy WebP or JPEG at `quality=90`) uses $\text{YUV 4:2:0}$ chroma subsampling, which discards $75\%$ of color detail and introduces integer quantization error.
  * In iterative loops, this causes noticeable chromatic degradation and shifts midtones/shadows.
  * **Fix**: Always pass conditioning reference images to the API using **lossless PNG or lossless WebP** with $100\%$ chroma preservation.
* **True Color Gamut Conversion vs. Pseudo-ICC Tagging**:
  * Blindly attaching sRGB ICC profile bytes (`icc_profile=srgb_bytes`) to PIL images without transforming pixel values misinterprets wide-gamut (Display P3) data, exaggerating magenta and reddish skin saturation.
  * **Fix**: Always convert pixel channels via `ImageCms.buildTransform` / `standardize_image_to_srgb()` so wide-gamut uploads and crops are converted mathematically into sRGB before saving or forwarding to the API.
* **Reference Conditioning Resolution Bounds & 4K Degradation**:
  * Legacy input gates previously clamped `max_dimension=2048`. For native 4K outputs (such as 5504×3072 in 1.85:1 aspect ratio), downscaling to 2048px discards 86% of pixel area, forcing the model to hallucinate micro-textures from low-res conditioning and compounding generational pixelation across multi-turn chains.
  * **Fix**: Always set `max_dimension=5504` (the native 4K maximum dimension of `gemini-3-pro-image`) across all reference input gates.
* **Dual-Reference Anchoring for Multi-Turn In-Place Edits (Turn ≥ 2)**:
  * In iterative refinement, styling, and prop edits, conditioning solely on the immediate parent canvas causes the model's subtle intrinsic generative bias to compound over successive turns.
  * **Solution**: On Turn $\ge 2$, pass both the Turn-0 pristine root image (as Reference #1) and the immediate parent canvas (as Reference #2). Instruct the model to perform in-place edits on Reference #2 while strictly locking color temperature, neutral white balance, and background chromaticity to Reference #1.

---

### 4. Pre-Inference Prohibited Content Interceptions (`prohibited_content` / 400 Bad Request)
* **The Pitfall**:
  * Google's Generative AI pre-call input safety classifiers will intercept and reject prompts (`Error code: 400 - prohibited_content`) before inference if system prompt few-shot examples or instructions contain references to minors (`"young boy"`, `"young girl"`, `"child"`) paired with body anatomy (`"torso / chest"`, `"legs"`), bare skin/hair (`"bare-headed"`), or clothing modification instructions.
* **Best Practice**:
  * Use neutral, age-agnostic subject descriptions in all system prompts and few-shot examples (e.g., `"model in the center"`, `"subject standing on the left"`, `"unadorned hair"`, `"secondary model in beige coat"`).
  * Maintain heuristic fallbacks (such as `_heuristic_spatial_grounding`) around vision analysis pre-passes so generation pipelines degrade gracefully rather than failing hard if safety filters trigger.

---

### 5. Google GenAI Client Timeout (`HttpOptions.timeout`) & Retry Amplification on 4K Multi-Image Synthesis
* **The Pitfall**:
  * Multi-image 4K image synthesis with `gemini-3-pro-image` (Nano Banana Pro) can take $400\text{–}500+$ seconds under high Google Cloud backend load.
  * A default `HttpOptions(timeout=300000)` (300s) causes the client SDK to abort with `APITimeoutError: Request timed out. This is a client-side timeout.`
  * If a generic retry wrapper catches `"timeout"` on image synthesis, it re-submits the entire 4K generation request from scratch, compounding user wait times to $10\text{–}20$ minutes.
* **Best Practices**:
  1. Configure `GENAI_TIMEOUT_SECONDS = 900` (15 minutes) for clients performing 4K multi-image synthesis.
### 6. In-Place Image Editing vs. Generative Prompt Interference in Multi-Modal Conditioning
* **The Pitfall (Text-to-Image Cross-Attention Override)**:
  * In multimodal image editing with `gemini-3-pro-image`, supplying long narrative scene descriptions (~300 words) causes text cross-attention conditioning to dominate over reference image conditioning.
  * For uploaded/external photos (which have no prior latent history with the prompt or seed), the model treats the narrative as a text-to-image prompt and synthesizes a completely new image from scratch instead of modifying the reference photograph.
* **The Solution**:
  * Use a concise, single-pass **In-Place Photographic Edit Directive** specifying only the target delta (e.g., garment or prop replacement) and strict invariance rules.
  * Strip out narrative prose descriptions and prompt bloat.
  * To prevent the generative model's intrinsic warm daylight bias from shifting hues on skin, grass, and sky, explicitly lock Kelvin color temperature, neutral white balance, and chromaticity in the photorealism directive.

---

## Cloud Deployment, Containers & CI/CD

### 7. FastAPI Packaging in Multi-Stage Docker with `uv`
* **Python Path in Containers**: When code is organized under `src/app/`, Uvicorn requires `PYTHONPATH=/app/src` so `from app.config import get_settings` resolves cleanly:
  ```dockerfile
  ENV PYTHONPATH=/app/src
  CMD ["/app/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
  ```
* **Multi-Stage Build**: Use `node:22-alpine` for building frontend assets and copy `/build/dist` directly into `/app/src/frontend/dist` in the Python runtime stage.

---

### 8. Firebase Hosting CDN Rewrites vs. Direct Cloud Run Routing (60s Timeout Limit)
* **The Pitfall (60-Second Proxy Ceiling)**:
  * Firebase Hosting CDN rewrites (`"source": "/api/**", "run": { ... }`) have a hardcoded, non-configurable **60.0-second reverse proxy timeout**.
  * Heavy generative workflows—such as multi-image wardrobe composition using Nano Banana Pro (`gemini-3-pro-image`) at **4K resolution**—routinely take $45\text{–}90$ seconds.
  * When a request takes $>60$ seconds, Firebase Hosting drops the client connection and returns an empty/HTML `502 Bad Gateway` or `504 Gateway Timeout`, even though Cloud Run continues running and finishes successfully in the background.
* **The Solution (Direct Cloud Run API Base URL)**:
  * Cloud Run natively supports up to 3600s timeouts (configured to `300s`).
  * In the frontend (`apiClient.js`), dynamically prefix API calls with `VITE_API_URL` when deployed:
    ```javascript
    export const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');
    export function buildApiUrl(path) {
      if (!path || path.startsWith('http://') || path.startsWith('https://')) return path;
      return `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`;
    }
    ```
  * In the CI/CD build step, inject `VITE_API_URL=https://fashion-art-director-<hash>.asia-southeast1.run.app`.
  * Enable CORS origins on FastAPI (`CORSMiddleware`) for the Firebase Hosting domain (`https://<project-id>.web.app`).
  * **Result**: Bypasses the 60s proxy timeout, unlocking the full 300s execution window for heavy 4K Pro model generations.

---

### 9. Keyless CI/CD via Workload Identity Federation (WIF)
* **OIDC Provider Configuration**: When creating GitHub OIDC providers with `--attribute-mapping`, provide `--attribute-condition` matching the repository claim to satisfy GCP IAM security constraints:
  ```bash
  gcloud iam workload-identity-pools providers create-oidc "github-actions-provider" \
    --project="ai-art-director-prod" \
    --location="global" \
    --workload-identity-pool="github-actions-pool" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
    --attribute-condition="assertion.repository == 'zacangzz/fashion-art-director'"
  ```
* **GitHub Actions Workflow**: Authenticate securely using `google-github-actions/auth@v2` without storing long-lived service account keys in repository secrets.

---

### 10. Cloud Storage Image Delivery on Cloud Run (Signed URLs vs. Direct Streaming)
* **The Pitfall**: Calling `blob.generate_signed_url(version="v4")` from Cloud Run with default Compute Engine service account credentials fails with:
  ```
  you need a private key to sign credentials. the credentials you are currently using <class 'google.auth.compute_engine.credentials.Credentials'> just contains a token.
  ```
* **Root Cause**: Compute Engine metadata credentials injected on Cloud Run are token-only and do not possess an RSA private key for local V4 signature generation.
* **The Solution**: Have the FastAPI image delivery endpoint (`/api/images/{file_path:path}`) directly download and serve bytes from the Cloud Storage bucket (`blob.download_as_bytes()`) with HTTP caching headers (`Cache-Control: public, max-age=86400`).
* **Benefits**:
  * Works natively with the service account's `roles/storage.objectAdmin` role without requiring private key management or IAM signBlob RPCs.
  * Eliminates 307 redirect roundtrips and avoids broken image states from expired signed URLs.
  * Enables clean, consistent browser/CDN caching against `/api/images/...`.

---

### 11. pnpm v12 Build Scripts in Multi-Stage Docker (`ERR_PNPM_IGNORED_BUILDS`)
* **The Pitfall**: In pnpm v10+, lifecycle build scripts (e.g., `esbuild`, `protobufjs`, `@firebase/util`) are blocked by default in CI/non-interactive environments unless approved. If `allowBuilds` is configured in `pnpm-workspace.yaml`, omitting that file prior to `pnpm install` in Docker fails with `ERR_PNPM_IGNORED_BUILDS`.
* **Fix**: Always copy `pnpm-workspace.yaml` alongside `package.json` and `pnpm-lock.yaml` before running `pnpm install --frozen-lockfile`:
  ```dockerfile
  COPY src/frontend/package.json src/frontend/pnpm-lock.yaml src/frontend/pnpm-workspace.yaml ./
  RUN pnpm install --frozen-lockfile
  ```

---

## Frontend & Styling Architecture

### 12. Global CSS Consolidation & Component Class Preservation
* **The Pitfall**: In large frontend refactorings, replacing a monolithic stylesheet (e.g., `index.css`) with a concise set of generic design-token classes without simultaneously rewriting the JSX class names in every component strips all component-specific CSS selectors (`.ratio-btn`, `.category-card`, `.tag-chip`, `.prompt-review-card`, `.lever-item`, etc.).
* **Visual Symptom**: The app renders as raw unstyled HTML with broken grids, lost card backdrops, and unformatted controls.
* **Best Practice**:
  * **Additive Extension First**: Introduce new atomic UI primitive classes (`.btn-primitive`, `.modal-*`, `.badge-*`, `.card-*`) alongside existing component styles.
  * **Component-by-Component Migration**: Migrate JSX components to use shared UI primitives in synchronized passes, only pruning legacy classes once zero JSX files reference them.

---

## Gemini 4 & Nano Banana 3 Migration

### 13. Gemini 4 Hydrogen & Nano Banana 3 API Rules (`google-genai >= 3.8.0`)
* **SDK & `v1` vs `v1beta`**: `google-genai >= 3.0.0` defaults to stable `v1` (`v1` `GenerationConfig` drops `temperature`, `top_p`, and `top_k`). Core `1K`/`2K`/`4K` generation on `gemini-nano-banana-3` works on `v1`, while `8K`, `background="transparent"`, `mime_type="image/png"`, `image_config.task`, and hard-mask `annotations` require `v1beta`.
* **Gemini 4 Hydrogen (`gemini-4-hydrogen`)**: Supports `thinking_level` values `"low"`, `"medium"`, `"high"` (default), and `"xhigh"`, and rejects `"minimal"`. Vision analysis calls in this repo use `thinking_level="low"` and omit `temperature`.
* **Nano Banana 3 (`gemini-nano-banana-3`)**: Paid tier only. Supports `1K`, `2K`, `4K`, and `8K` (clamp `512px`/`0.5K` to `1K`). Omit `max_output_tokens`, and do **not** send `thinking_level="low"` (NB3 rejects `"low"` with `400 INVALID_ARGUMENT`; valid values are `"minimal"`, `"medium"`, and `"high"`).
* **Interactions Usage Fields**: `client.interactions.create()` reports token usage under `usage.total_input_tokens`, `usage.total_output_tokens`, and `usage.total_thought_tokens`. Bill `total_thought_tokens` at the output token rate.
* **PDF Inputs (`type: "document"`)**: Inline PDFs (`application/pdf`) in `client.interactions.create` must use `{"type": "document", "mime_type": "application/pdf", "data": <b64>}`. Sending PDF bytes with `"type": "image"` fails on `v1` / `gemini-4-hydrogen` with `400 - Unable to process input image`.
* **Interactions SDK Exceptions**: `google-genai >= 3.x` Interactions calls raise `APIStatusError` (with `.status_code`), not `genai.errors.APIError` (with `.code`). Check both attributes for HTTP error mapping and retries.

---

## Firebase Authentication

### 14. Firebase Admin SDK `verify_id_token(..., check_revoked=True)` IAM Requirement
* **The Pitfall**: Calling `auth.verify_id_token(token, check_revoked=True)` adds a live Firebase Auth `get_user` RPC on every request. On Cloud Run, if the runtime service account lacks `roles/firebaseauth.viewer` (`firebaseauth.users.get`), every authenticated request fails with `401` (`INSUFFICIENT_PERMISSION`). Unit tests that mock `verify_id_token` do not catch this.
* **Fix**: Use local JWT verification when the app already enforces user status per request in Firestore (`get_current_user`), or explicitly grant `roles/firebaseauth.viewer` to the Cloud Run service account if immediate Firebase-Console-level revocation is required:
  ```python
  # Local signature check (no per-request Auth RPC or firebaseauth.viewer role needed)
  decoded_token = auth.verify_id_token(token)
  ```
