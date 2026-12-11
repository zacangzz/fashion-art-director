
# Repository instructions
- Do not, under any circumstances, read any .env file

## Code

- Write the least code that fully solves the task. Unnecessary length is a defect.
- Keep code neat, readable, correct, and complete. Avoid clever one-liners and cryptic names.
- Keep style consistent. Match the naming, patterns, structure, and formatting of existing code. Where existing code conflicts with this file, follow this file in new or changed code only.
- Reuse existing code and the standard library before adding code or dependencies.
- Remove redundant calculations, copies, aliases, wrappers, and abstractions. Add no speculative features or configuration. Do not handle hypothetical cases; raise a clear error instead.
- Fail loudly and verbosely. Validate inputs and key assumptions at boundaries and after major steps. Raise errors that state what failed, the actual and expected values, and why. Catch specific exceptions only where you can recover or add context; otherwise let them propagate. Never use bare `except`, silent `pass`, or fallback values that hide a failure. Check that new code fails as intended on bad input. Keep existing meaningful checks; they are not unnecessary length.
- Before finishing, shorten anything that stays readable when shorter.

## Structure

- Order code in the steps a person would follow by hand. Example: basic calculations, candidate evaluation, decisions, construction, application.
- Give each function one responsibility. Balance size: do not combine unrelated steps, and do not split code into small helpers that force the reader to jump around. Extract a helper only when its name clarifies a step or removes duplication.
- Build functions to compose. Each takes explicit inputs and returns its result. Do not mutate inputs or use hidden global state. Keep I/O at the edges. You can then change one function or combine it with others without changing the rest. Do not add options for unrequested needs.
- Use a class when state and behavior belong together. Prefer composition over inheritance, and document what collaborating objects own and do.
- Keep nesting shallow. Use guard clauses and clear conditions.

## Names, types, comments

- Use descriptive names for intermediate values, masks, indices, and results. Keep conventional names (`X`, `y`) and explain them.
- Start each module with a docstring that states its purpose and reading order. Give every public class and function a docstring. State inputs, outputs, raised exceptions, array shapes, and assumptions not clear from names and type hints. Document class attributes needed to understand the algorithm.
- Comment why, not what: non-obvious reasoning, math choices, weighting, stopping conditions, tie-breaking.
- Add precise type hints to new or changed parameters, returns, and class attributes. Avoid `Any`. Let obvious local types be inferred.

## Python

- Use `uv` for dependencies and Python commands. Do not edit `.venv/`.
- Follow PEP 8.

## Jupyter notebooks

- Edit only the requested section. Read earlier cells. Reuse their imports, variables, and results.
- Keep analysis concise and explainable. Keep data-quality checks and statistical interpretation.
- Start each added or changed code cell with a one-line purpose comment. Add other comments or a short Markdown note only when they clarify the analysis.
- Copy data only to preserve the original.
- To show a DataFrame, make it the final expression of the cell. Use `print()` for explanatory or intermediate output. Do not import display helpers.
- Run changed cells in order with their prerequisites. Inspect the results. Report changes and execution limits.

## Prose

Applies to answers, reports, comments, docstrings, Markdown cells, and commit bodies. Follow ASD-STE100 Simplified Technical English:

- Use short sentences: 20 words or fewer for instructions, 25 or fewer for descriptions. One idea per sentence.
- Use active voice, simple present tense, and imperative verbs for instructions.
- Use one word for one meaning, everywhere. Prefer common words. Keep technical terms and code identifiers exact.
- Keep articles and verbs. Do not write telegraphic text.
- Avoid idioms, unclear pronouns, and noun strings of more than three words.
- Put the main point first. Use lists for steps. Keep paragraphs short.
- Precision and required detail override brevity.

## Git and commits

- Ask for permission before any git command that changes state. Read-only commands need none.
- When you commit, make atomic commits: one logical change per commit. Keep the repository working after each commit.
- When asked to write a commit message, return only the message.
- Subject: `<type>[optional scope][!]: <brief, specific description>`. Write the description in imperative mood.
- Types:
  - `feat`: New feature
  - `fix`: Bug fix
  - `docs`: Documentation only
  - `refactor`: Code change that neither fixes a bug nor adds a feature
  - `test`: Added or corrected tests
  - `chore`: Build process, tooling, or dependencies
  - `ci`: CI/CD configuration
- Add a body after a blank line only when the reason needs explanation. State what changed and why, not implementation steps.
- Mark breaking changes with `!` before the colon or a `BREAKING CHANGE: <explanation>` footer.

## LESSONS.md
* when something new about API is learnt or discovered throuought the iteration and development process, request permission from the user to allow update of the lessons learnt in LESSONS.md with proposed entry
* in writing lessons learnt: be concise, keep it short and sweet, cover the main points and where necessary include appropriate code snippets or commands for clarity

## Gemini Interactions API (`client.interactions.create`) Guidelines

### 1. Structured JSON Output (`response_format`)
* **NEVER** use `{"type": "json"}` in `response_format`. The value `'json'` is **NOT** a supported type and will throw a `400 Bad Request` (`The value 'json' is not supported for 'type' at 'response_format'`).
* Supported values for `type` in `response_format` are: `'audio'`, `'text'`, `'number'`, `'integer'`, `'object'`, `'image'`, `'array'`, `'video'`, `'string'`, `'boolean'`.
* To request JSON / Structured Output from Gemini models, always configure `type: "text"` with `mime_type: "application/json"`:

```python
# PROPER PATTERN: JSON / Structured Text Output
interaction = client.interactions.create(
    model="gemini-4-hydrogen", # or gemini-3.5-flash-lite
    input=user_prompt,
    system_instruction=system_prompt,
    response_format={
        "type": "text",
        "mime_type": "application/json",
        # Optional Pydantic/JSON schema:
        # "schema": MyModel.model_json_schema()
    },
    generation_config={
        "thinking_level": "low",
    }
)
output_json_str = interaction.output_text
```

### 2. Image Generation Output (`response_format`)
```python
# PROPER PATTERN: Image Output (Nano Banana 3)
interaction = client.interactions.create(
    model="gemini-nano-banana-3", # or gemini-nano-banana-2.1
    input=input_items_or_prompt,
    response_format={
        "type": "image",
        "aspect_ratio": "16:9", # supported: 1:1, 16:9, 9:16, 4:3, 3:4, etc.
        "image_size": "4K", # 1K, 2K, 4K (v1); 8K requires v1beta
    }
)
```

## Frontend Architecture & Design System Guidelines

When modifying existing pages or creating new views in `src/frontend/`:

1. **Design System & Aesthetics ([DESIGN.md](file:///Users/zacang/Documents/datascience/image-gen-pipeline/DESIGN.md))**:
   - Follow the **Gallery Lumina** light editorial theme defined in `src/frontend/src/index.css` `:root`:
     - Canvases and surfaces: `--bg-dark` / `--bg-canvas` (`#f9f9fb`, Gallery Chalk), `--bg-surface` (`#ffffff`, Pure Optic White), `--bg-surface-elevated` / `--bg-inset` (`#f4f4f6`), `--bg-surface-hover` (`#ebf3fe`), `--bg-surface-active` (`#dbeafe`).
     - Hairline borders: `--border-color` (`#eeeef2`), `--border-color-hover` (`#e2e4e9`), `--border-focus` (`#2563eb`).
     - Typography colors: `--text-primary` (`#18181b`), `--text-secondary` (`#52525b`), `--text-tertiary` / `--text-muted` (`#71717a`), `--text-inverse` (`#ffffff`).
     - Accents: Sky Blue (`--accent-primary`: `#2563eb`, `--accent-primary-hover`: `#1d4ed8`, `--accent-vibrant`: `#3b82f6`), Emerald (`--accent-secondary`: `#10b981`), Amber (`--accent-warning`: `#f59e0b`), Crimson (`--accent-danger`: `#ef4444`).
     - Radii and Vitrine Glass: Sharp `0px` radii (`--radius-xs` to `--radius-xl`), `--radius-pill` (`9999px`), and translucent header glass (`rgba(255, 255, 255, 0.88)`, `backdrop-filter: blur(20px) saturate(160%)`).
   - Typography: Use `--font-serif` (`'Bodoni Moda', Georgia, 'Times New Roman', serif`) for editorial titles, `--font-sans` (`'Hanken Grotesk', 'Inter', system-ui, -apple-system, sans-serif`) for UI copy and buttons, and `--font-mono` (`'JetBrains Mono', 'Fira Code', monospace`) for technical metadata, resolutions, aspect ratios, and seeds.

2. **Atomic UI Primitives & Composition (`components/ui/`)**:
   - **Always compose shared UI primitives** ([`Button`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Button.jsx), [`Modal`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Modal.jsx), [`Badge`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Badge.jsx), [`Card`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Card.jsx), [`Select`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Select.jsx), [`Input`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Input.jsx), [`Slider`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/components/ui/Slider.jsx)) from `src/frontend/src/components/ui/` instead of writing ad-hoc raw elements.
   - Avoid creating duplicate modal backdrops, button classes, or custom badges.
   - Apply **Composition over Inheritance** with clear, modular props.

3. **State Management & Custom Domain Hooks (`hooks/`)**:
   - Keep page and coordinator components (like [`App.jsx`](file:///Users/zacang/Documents/datascience/image-gen-pipeline/src/frontend/src/App.jsx)) lean (~150–250 lines).
   - Encapsulate domain workflows, API integrations, and transient state into custom React hooks in `src/frontend/src/hooks/` (e.g. `useMoodboardAnalysis`, `useRefinementStudio`, `useWardrobeComposer`, `useLineageHistory`).
   - Do NOT introduce heavy external state management libraries when simple modular hooks work.

4. **UX, Accessibility & Keyboard Ergonomics**:
   - Modals and drawers must support `Esc` key dismissal, backdrop click dismiss, and body scroll locking.
   - Support `Cmd/Ctrl + Enter` keyboard shortcuts for prompt submissions and refinement chats.
   - Ensure high typographic contrast and semantic ARIA labeling for all interactive controls.