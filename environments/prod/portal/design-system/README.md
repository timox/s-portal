# Portal Admin Design System

A cohesive, professional design system for an **internal administration web portal** — a dense, desktop-first SPA that gives an administrator one place to launch internal apps, manage remote-desktop / SSH connections, run a mesh VPN, transfer files through antivirus quarantine, and read several admin views. Authentication is SSO; what a user sees depends on their groups.

It is **not** a marketing system. The reference vibe is a pro cloud console / internal dashboard: clear, dense, sober, legible — never playful or over-colored.

## Source / context

This system is modeled on the real **EXAMPLE "Portail" console d'administration** (a French fire-and-rescue service internal portal). The reference screens provided by the user:

- **Accueil** — application grid (portal, Guacamole, LinShare, LinShare Admin, pingvin, Vaultwarden, Tailnet, Intranet, MSS/ANSSI).
- **Connexions RDP** — AD account card + grouped manual/RDWeb connections with protocol & status badges and per-row credential selectors.
- **Connexions Guacamole** — nested connection folders, Lancer / Configurer per row.
- **Transfert sécurisé** — quarantine & scan log: summary tiles + a scanned-files table.
- **Configuration système** — read-only key/value sections + a service security matrix.
- **Matrice ACL** — counter tiles + HAProxy/DNS/group enforcement table + raw `haproxy.cfg` excerpt.
- **Logs containers** — host/container picker + dark scrolling terminal.

Real domains/services referenced: `*.example.com`, Keycloak SSO, oauth2-proxy, HAProxy auth-request, Headscale/Tailnet, Guacamole, Vaultwarden, LinShare, MSS (ANSSI).

> No codebase or Figma was provided — the system is reconstructed faithfully from annotated screenshots of the live product plus the user's written visual direction.

---

## CONTENT FUNDAMENTALS

- **Language: French.** All UI copy is French (`Connexions`, `Mes identifiants`, `Lancer`, `Renouveler`, `Rafraîchir`, `Aucun résultat`). Keep it French.
- **Voice:** first person for the user's own scope — `Mon compte AD`, `Mes identifiants`, `Mes Services Sécurisés`. Neutral/impersonal for system actions and admin views — `Transfert sécurisé`, `Configuration système`, `Politique TTL`.
- **Tone:** terse, operational, factual. Labels are short noun phrases (`Bastion ephemere`, `Gestion apps`, `Logs containers`). Buttons are imperative verbs (`Lancer`, `Synchroniser RDWeb`, `Ajouter`, `Configurer`, `Valider`, `Annuler`).
- **Casing:** Sentence case for titles and buttons. UPPERCASE only for (a) tiny section labels in the sidebar and table headers (`NAVIGATION`, `MON COMPTE`, `ADMINISTRATION`, `DATE`, `VERDICT`) and (b) hard-status badges echoing the backend (`SAIN`, `INFECTÉ`, `ACTIF`, `INACTIF`, `RDP`, `SSH`). Verdicts/protocols stay in the backend's own casing.
- **Technical literals are sacred and monospace:** hostnames, logins, file names, sizes, durations, config values (`WP-DSI-ADM.example.lan`, `admin_jdoe@example.lan`, `ocr_recueil.ocrf`, `19 Mo`, `4h (14400s)`, `_oauth2_proxy`). Never translate or prettify them.
- **Numbers/units stay French/metric:** `19 Mo`, `87 Ko`, `0 o`, `30min (1800s)`, dates `15/06/2026 20:22:38`.
- **Helper text** is a short factual sentence under the field (`Le secret sera purgé automatiquement à l'expiration.`).
- **No emoji. No exclamation. No marketing adjectives.** Severity is carried by color + a status word, not by punctuation.

---

## VISUAL FOUNDATIONS

**Layout.** Fixed vertical navigation sidebar on the left (`248px`) + content area on the right. Content area = a fixed section header (title + actions, `60px`, white, bottom-bordered) over a scrolling body padded `24–32px`. Body content sits on a very light gray app background (`--surface-app`, gray-100); cards/tables/panels are white.

**Sidebar = the brand.** Always **dark navy** (`--navy-900` `#0E1A2E`), light text. Three grouped sections (`Navigation` / `Mon compte` / `Administration`) with tiny uppercase muted labels. The **active item is a solid blue fill** (`--accent`) with white text. Hover on inactive items = `--navy-800` wash. A user block pins to the bottom: square blue avatar (initial) + name + email + logout icon.

**Color = one hue per intent.** A single blue (`--blue-600 #2563EB`) for every primary action, link, focus ring, and active state — no competing blues. Semantic colors are each a single hue: green `#16A34A` success, red `#DC2626` danger, amber `#D97706` warning, plus a slate-based neutral gray scale that harmonizes with the navy. Each intent ships as `solid` + a tinted `wash` + a readable text shade. See `tokens/colors.css`.

**Type.** `Public Sans` for UI, `JetBrains Mono` for code/hosts/filenames/sizes/log output. Scale `12/13/14/16/18/20/24`, body `14`, weights `500/600/700`. Tabular numerals in tables. (Both are Google Fonts substitutions — see Iconography/caveats.)

**Spacing & density.** Strict `4 / 8 / 12 / 16 / 24 / 32 / 48` scale. **Compact by intent** — table rows ~`40px`, controls `28px` (sm) / `34px` (md), nav items `~36px`. The goal is "see a lot without drowning": tight but never cramped.

**Radii.** `4` small (badges, inputs, sm buttons), `8` standard (buttons, panels, menus), `12` cards/modals, `full` for status dots, avatars, and pill badges.

**Borders.** Hairline `1px` borders everywhere (`--border-subtle` gray-200 for structure, `--border-default` gray-300 for inputs). Tables and cards are defined by these hairlines + a faint shadow, not heavy rules.

**Shadows.** Four slate-tinted levels (`xs/sm/md/lg`) — cards rest at `sm`, hover lifts to `md` (+`translateY(-1px)`), modals at `lg`. A visible 3px blue **focus ring** (`--focus-ring`) on every interactive element. No glows, no colored drop-shadows.

**Cards.** White, `12px` radius, `--border-subtle` + `--shadow-sm`. App/service cards are `interactive` (hover lift + pointer + focus ring). **Summary/counter tiles use a 3px colored left border** in the intent color — this is the one place a left-accent border is idiomatic (it comes straight from the live Transfert screen).

**Backgrounds.** Flat. No gradients, no imagery, no texture, no blur. The only dark surfaces are the sidebar (navy) and terminal/log areas (`#0B1220`, light mono text).

**Animation.** Restrained: `.12s ease` color/background/shadow transitions on hover/focus, a quick modal pop (`.14s` translate+scale+fade), a `.1s` menu fade. No bounces, no looping/decorative motion.

**Interaction states.** Hover: subtle background wash (`--surface-hover`) on rows/ghost buttons, darker fill on solid buttons (`--accent-hover`). Active/press: one step darker (`--accent-active`) — no shrink. Disabled: `opacity .5`, no shadow. Selected table/list row: `--surface-selected` (blue-50). Infected/error rows: full-row `--danger-wash` / `--warning-wash` tint.

**Badges & status — one unified system.** A single `Badge` with five tones × (square|pill) × (outline|solid) × (optional mono) covers protocols (`RDP/SSH/VNC`, solid mono), statuses (`Prêt/Expiré`, pill), verdicts (`SAIN/INFECTÉ`), enforcement (`ACTIF/INACTIF`), and meta. `StatusDot` is the small colored dot: green=valide, red=expiré, gray=absent, amber=à renouveler. Never invent a second badge style.

**Transparency/blur:** only the modal overlay (`rgba(15,23,42,.55)`), no backdrop blur.

---

## ICONOGRAPHY

- **Library: [Lucide](https://lucide.dev)** (outline, ~1.5–2px stroke) — loaded from CDN (`unpkg.com/lucide`). It matches the live product's thin line icons (key, monitor, folder, shield, globe, lock, sliders, terminal). Usage: `<i data-lucide="name"></i>` then `lucide.createIcons()`.
- **Sizing:** `16px` in buttons/rows/menus, `18px` in banners, `40–44px` app/service tiles (icon centered on a tinted square in the app's intent tone).
- **App tiles** use a colored icon glyph on a soft wash square (blue / amber / green / neutral per service), echoing the colorful service logos in the original portal — but unified to the palette instead of raw vendor logos.
- **No emoji. No unicode-glyph icons** beyond the terminal cursor `▍` and the em-dash `—` placeholder for empty cells.
- **Substitution flag:** the live portal ships real vendor logos (Vaultwarden, LinShare, Tailscale…). Those are proprietary and were **not** provided, so app tiles use tinted Lucide glyphs as stand-ins. Provide SVG/PNG logos if you want exact branding.

---

## Index / manifest

**Foundations**
- `styles.css` — global entry (import this one file). `@import`s everything below.
- `tokens/colors.css` · `typography.css` · `spacing.css` · `radii.css` · `shadows.css` · `fonts.css`

**Foundation cards** (`guidelines/*.card.html`) — Design System tab: color (primary, sidebar, semantic, neutral), type (scale, families), spacing (scale, radii & shadows).

**Components** (`window.PortalAdminDesignSystem_d1545d`)
- `components/core/` — `Button`, `IconButton`, `Badge`, `StatusDot`, `Card`
- `components/forms/` — `Field`, `Input`, `Select`, `Checkbox`
- `components/feedback/` — `Banner`, `Dialog`
- `components/navigation/` — `Tabs`, `Menu`

Each directory has a `*.card.html` specimen, and each component a `.d.ts` + `.prompt.md`.

**UI kit** — `ui_kits/portal/` — interactive click-through of the EXAMPLE portal: `index.html` (shell + nav), `Sidebar.jsx`, `parts.jsx`, `data.js`, and screens `AppsHome`, `RemoteConnections`, `Credentials`, `SecureTransfer`, `LogsViewer` (multi-stream), `ConfigConsole`.

**Skill** — `SKILL.md` (Agent-Skills compatible).
