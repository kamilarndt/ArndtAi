//! Markdown w odpowiedziach asystenta (runda 18, T30: pipeline zwendoriowany).
//!
//! Wejście: surowy tekst modelu. Wyjście: gotowe wiersze (spany + tło), które
//! `tui.rs` wstawia w scrollback bez własnej interpretacji treści.
//!
//! T30 podmienia ręczny parser na zwendoriowany pipeline:
//!
//! - struktura dokumentu: `pulldown-cmark` 0.13 przez
//!   `xai-grok-markdown-core::offset_events` (dokładnie ta sama konfiguracja
//!   opcji co render Grok Build — GFM, tabele, skreślenia `~~`, matematyka,
//!   listy zadań),
//! - kolorowanie kodu: `syntect` 5.3 przez `xai-grok-markdown::Syntect`
//!   (dwieście+ gramatyk z two-face, motyw `tokyo-night.tmTheme`);
//!   zakresy syntect mapujemy na czterokolorową paletę `groknight`, więc
//!   style `Line` nie zmieniają się dla TUI,
//! - szerokości: `unicode-width` 0.2 (CJK i emoji liczą się jako 2 kolumny,
//!   znaki łączące jako 0).
//!
//! Kontrakt wizualny z `docs/re/tui-parity.md` zostaje (mapujemy na ISTNIEJĄCY
//! model `Line`/style, sygnatur używanych przez TUI nie ruszamy):
//!
//! - nagłówki `#`–`###` → pogrubiony tekst bez hashy,
//! - `**x**` → bold, `*x*` / `_x_` → kursywa, `` `x` `` → inne tło (ta sama paleta),
//! - listy `-` / `1.` → wcięcie + punktor `•` (numeracja w listach numerowanych),
//! - blok ``` z językiem → ramka z etykietą w prawym górnym narożniku
//!   (od T30: ramka trzyma obie krawędzie także poniżej 40 kolumn),
//! - cytat `>` → pionowa kreska z lewej, przygaszony tekst,
//! - tabela `| a | b |` → prosta siatka `│`; od T30 treść komórek ZAWIJA się
//!   do szerokości ekranu zamiast ucinać z `…` (defekt P1 z diagnozy).
//!
//! Świadomie pominięte (zostają dosłownym tekstem): obrazy inaczej niż podpis
//! plus adres, HTML, LaTeX (dosłowne `$…$`), mermaid (zwykły blok kodu),
//! pojedyncze `~` (nie skreślenie). Link zostaje tekstem podkreślonym plus
//! adres w nawiasie, obraz — sam podpis plus adres.
//!
//! Renderer nie panikuje na niepełnym markdownie: brak zamknięcia `**`, `*`,
//! `` ` `` albo ``` zostaje sparsowany do końca wejścia tak, jak przyszedł
//! (pulldown-cmark nigdy nie zwraca błędu — każde wejście jest jakimś dokumentem).

use crate::tui::{BG_LIGHT, FG, FG_DARK, GRAY, GRAY_DIM, GREEN, MAGENTA, ORANGE};
use pulldown_cmark::{CodeBlockKind, Event, HeadingLevel, Tag, TagEnd};
use ratatui::style::{Color, Modifier, Style};
use ratatui::text::Span;
use std::cell::{Cell, RefCell};
use std::collections::{HashMap, VecDeque};
use std::hash::{Hash, Hasher};
use std::ops::Range;
use std::rc::Rc;
use std::sync::OnceLock;
use syntect::parsing::{ParseState, ScopeStack, SyntaxReference, SyntaxSet};
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};
use xai_grok_markdown::Syntect;
use xai_grok_markdown_core::offset_events;

/// Powyżej tylu linii blok kodu jest obcinany z `… (N wiecej)`.
pub const CODE_MAX_LINES: usize = 200;
/// Reguła `---` — ten sam znak co w `tui.rs` (`RULE`).
pub const RULE_TEXT: &str = "\u{2014}\u{2014}";
/// Punktor listy nienumerowanej.
pub const BULLET: char = '\u{2022}'; // •

const KEYWORD: Color = MAGENTA;
const STRING: Color = GREEN;
const NUMBER: Color = ORANGE;
const COMMENT: Color = GRAY_DIM;

/// Jeden gotowy wiersz: tło całego wiersza (dziś zawsze `None`) i spany.
#[derive(Clone, Debug)]
pub struct Line {
    pub bg: Option<Color>,
    pub spans: Vec<Span<'static>>,
}

impl Line {
    fn blank() -> Line {
        Line {
            bg: None,
            spans: Vec::new(),
        }
    }

    fn plain(spans: Vec<Span<'static>>) -> Line {
        Line { bg: None, spans }
    }

    /// Cały tekst wiersza — testy i szukanie liczą po nim, nie po stylach.
    #[cfg_attr(not(test), allow(dead_code))]
    pub fn text(&self) -> String {
        self.spans.iter().map(|s| s.content.as_ref()).collect()
    }
}

/// Podstawowe style treści — kolory wyłącznie z palety `groknight`, żeby
/// motyw `jasny` (`theme::recolor`) miał dla nich odpowiednik.
fn body() -> Style {
    Style::default().fg(FG_DARK)
}

fn bold() -> Style {
    Style::default().fg(FG).add_modifier(Modifier::BOLD)
}

fn italic() -> Style {
    Style::default().fg(FG_DARK).add_modifier(Modifier::ITALIC)
}

fn code_style() -> Style {
    Style::default().fg(FG).bg(BG_LIGHT)
}

fn dim() -> Style {
    Style::default().fg(GRAY)
}

fn frame_style() -> Style {
    Style::default().fg(GRAY_DIM)
}

/// Szerokość w kolumnach terminala: CJK i emoji liczą się jako 2, znaki
/// łączące jako 0 (`unicode-width` — naprawia zawijanie CJK/emoji).
fn width_of(text: &str) -> usize {
    UnicodeWidthStr::width(text)
}

fn char_width(ch: char) -> usize {
    UnicodeWidthChar::width(ch).unwrap_or(0)
}

/// Najdłuższy prefiks `text` o szerokości ekranowej co najwyżej `max`.
fn take_width(text: &str, max: usize) -> String {
    let mut out = String::new();
    let mut used = 0usize;
    for ch in text.chars() {
        let w = char_width(ch);
        if used + w > max {
            break;
        }
        out.push(ch);
        used += w;
    }
    out
}

fn spaces(n: usize) -> String {
    " ".repeat(n)
}

// ── Wejście ─────────────────────────────────────────────────────────────────

/// Renderuje tekst asystenta do wierszy o zadanej szerokości.
pub fn render(text: &str, width: usize) -> Vec<Line> {
    let width = width.max(8);
    let events: Vec<(Event<'_>, Range<usize>)> = offset_events(text).collect();
    // Początki linii źródłowych — puste linie między blokami wykrywamy po
    // numerach linii (pulldown nie emituje eventów dla pustych linii).
    let mut starts = vec![0usize];
    for (i, byte) in text.bytes().enumerate() {
        if byte == b'\n' {
            starts.push(i + 1);
        }
    }
    let line_of = |offset: usize| {
        starts
            .partition_point(|&start| start <= offset)
            .saturating_sub(1)
    };
    let mut state = State::new(width);
    let mut pos = 0usize;
    render_blocks(&events, &mut pos, &mut state, &line_of);
    while state
        .out
        .last()
        .map(|line| line.spans.is_empty())
        .unwrap_or(false)
    {
        state.out.pop();
    }
    state.out
}

/// Stan renderu przechodzący przez rekurencję bloków.
struct State {
    width: usize,
    out: Vec<Line>,
    quote_depth: usize,
    lists: Vec<ListCtx>,
    items: Vec<ItemFrame>,
    checkbox: Option<String>,
    prev_line: Option<usize>,
}

struct ListCtx {
    ordered: bool,
    next: u64,
}

struct ItemFrame {
    marker: String,
    consumed: bool,
}

impl State {
    fn new(width: usize) -> State {
        State {
            width,
            out: Vec::new(),
            quote_depth: 0,
            lists: Vec::new(),
            items: Vec::new(),
            checkbox: None,
            prev_line: None,
        }
    }

    /// Dopisuje wiersze bloku; pusta linia źródłowa między treścią daje jeden
    /// pusty wiersz (jak dawne `pending_blank`).
    fn emit(&mut self, mut lines: Vec<Line>, start_line: usize, end_line: usize) {
        if lines.is_empty() {
            return;
        }
        let gap = match self.prev_line {
            Some(prev) => start_line > prev + 1,
            None => false,
        };
        if gap
            && !self.out.is_empty()
            && self
                .out
                .last()
                .map(|line| !line.spans.is_empty())
                .unwrap_or(false)
        {
            self.out.push(Line::blank());
        }
        self.out.append(&mut lines);
        self.prev_line = Some(end_line);
    }

    fn consume_item(&mut self) {
        for frame in self.items.iter_mut() {
            frame.consumed = true;
        }
    }

    /// Prefiksy wiersza akapitu: kreski cytatu + wcięcie listy (+ punktor dla
    /// pierwszego bloku punktu). Zwraca (pierwszy wiersz, kolejne wiersze).
    fn prefixes(&mut self) -> (Vec<Span<'static>>, Vec<Span<'static>>) {
        let mut first: Vec<Span<'static>> = Vec::new();
        let mut next: Vec<Span<'static>> = Vec::new();
        for _ in 0..self.quote_depth.min(3) {
            first.push(Span::styled("\u{2502} ", frame_style())); // │
            next.push(Span::styled("\u{2502} ", frame_style()));
        }
        let depth = self.items.len().saturating_sub(1);
        let indent = spaces(depth * 2);
        let marker = self
            .items
            .iter()
            .rfind(|frame| !frame.consumed)
            .map(|frame| frame.marker.clone())
            .unwrap_or_default();
        if marker.is_empty() {
            let pad = spaces(indent.len());
            first.push(Span::styled(indent, dim()));
            next.push(Span::styled(pad, dim()));
        } else {
            first.push(Span::styled(indent.clone(), dim()));
            first.push(Span::styled(marker.clone(), dim()));
            let cont = spaces(indent.len() + width_of(&marker));
            next.push(Span::styled(cont, dim()));
        }
        self.consume_item();
        (first, next)
    }
}

// ── Bloki ───────────────────────────────────────────────────────────────────

#[allow(clippy::too_many_arguments)]
fn render_blocks(
    events: &[(Event<'_>, Range<usize>)],
    pos: &mut usize,
    state: &mut State,
    line_of: &dyn Fn(usize) -> usize,
) {
    while *pos < events.len() {
        let (event, range) = (events[*pos].0.clone(), events[*pos].1.clone());
        let start_line = line_of(range.start);
        match event {
            Event::Start(tag) => {
                *pos += 1;
                render_block(tag, events, pos, state, line_of, start_line);
            }
            Event::End(_) => {
                *pos += 1;
                return;
            }
            Event::Rule => {
                *pos += 1;
                state.emit(
                    vec![Line::plain(vec![Span::styled(RULE_TEXT, frame_style())])],
                    start_line,
                    start_line,
                );
            }
            Event::Html(html) => {
                let end_line = line_of(range.end);
                *pos += 1;
                state.emit(literal_lines(&html.into_string()), start_line, end_line);
            }
            Event::Text(_)
            | Event::Code(_)
            | Event::InlineHtml(_)
            | Event::InlineMath(_)
            | Event::DisplayMath(_)
            | Event::FootnoteReference(_)
            | Event::SoftBreak
            | Event::HardBreak => {
                // Luźna treść inline poza blokiem (w praktyce się nie zdarza):
                // zbierz do granicy bloku jako akapit.
                let (segs, end_line) = collect_inline(events, pos, state, body(), line_of);
                let lines = wrap_groups(&segs, state, false);
                state.emit(lines, start_line, end_line);
            }
            Event::TaskListMarker(checked) => {
                *pos += 1;
                state.checkbox = Some(if checked {
                    "[x] ".to_string()
                } else {
                    "[ ] ".to_string()
                });
            }
        }
    }
}

fn render_block(
    tag: Tag<'_>,
    events: &[(Event<'_>, Range<usize>)],
    pos: &mut usize,
    state: &mut State,
    line_of: &dyn Fn(usize) -> usize,
    start_line: usize,
) {
    match tag {
        Tag::Paragraph => {
            // Cytat przygasza tekst (jak dotąd: `GRAY` zamiast `FG_DARK`).
            let base = if state.quote_depth > 0 {
                Style::default().fg(GRAY)
            } else {
                body()
            };
            let (segs, end_line) = collect_inline(events, pos, state, base, line_of);
            let lines = wrap_groups(&segs, state, true);
            state.emit(lines, start_line, end_line);
        }
        Tag::Heading { level, .. } => {
            let style = match level {
                HeadingLevel::H1 | HeadingLevel::H2 => bold(),
                HeadingLevel::H3 => Style::default().fg(FG).add_modifier(Modifier::BOLD),
                _ => Style::default().fg(GRAY).add_modifier(Modifier::BOLD),
            };
            let (segs, end_line) = collect_inline(events, pos, state, style, line_of);
            let groups = split_groups(&segs);
            let mut lines = Vec::new();
            for group in groups {
                lines.extend(wrap_segments(group, state.width, Vec::new(), Vec::new()));
            }
            state.emit(lines, start_line, end_line);
            state.consume_item();
        }
        Tag::BlockQuote(_) => {
            state.quote_depth += 1;
            render_blocks(events, pos, state, line_of);
            state.quote_depth = state.quote_depth.saturating_sub(1);
        }
        Tag::CodeBlock(kind) => {
            let info = match &kind {
                CodeBlockKind::Fenced(info) => {
                    info.split_whitespace().next().unwrap_or("").to_string()
                }
                CodeBlockKind::Indented => String::new(),
            };
            let mut body_text = String::new();
            let mut end_line = start_line;
            while *pos < events.len() {
                match &events[*pos].0 {
                    Event::End(TagEnd::CodeBlock) => {
                        end_line = line_of(events[*pos].1.start);
                        *pos += 1;
                        break;
                    }
                    Event::Text(text) => {
                        body_text.push_str(text);
                        *pos += 1;
                    }
                    Event::SoftBreak | Event::HardBreak => {
                        body_text.push('\n');
                        *pos += 1;
                    }
                    _ => {
                        *pos += 1;
                    }
                }
            }
            let mut rows: Vec<String> =
                body_text.split('\n').map(|line| line.to_string()).collect();
            if rows.last().map(|line| line.is_empty()).unwrap_or(false) {
                rows.pop();
            }
            let lines = code_rows(&rows, &info, state.width);
            state.emit(lines, start_line, end_line);
            state.consume_item();
        }
        Tag::List(first_number) => {
            state.lists.push(ListCtx {
                ordered: first_number.is_some(),
                next: first_number.unwrap_or(1),
            });
            render_blocks(events, pos, state, line_of);
            state.lists.pop();
            state.consume_item();
        }
        Tag::Item => {
            let marker = match state.lists.last() {
                Some(list) if list.ordered => format!("{}. ", list.next),
                _ => format!("{} ", BULLET),
            };
            if let Some(list) = state.lists.last_mut() {
                if list.ordered {
                    list.next += 1;
                }
            }
            state.items.push(ItemFrame {
                marker,
                consumed: false,
            });
            render_blocks(events, pos, state, line_of);
            state.items.pop();
            state.checkbox = None;
        }
        Tag::Table(_) => {
            let (header, body_rows, end_line) =
                collect_table(events, pos, state, line_of, start_line);
            let lines = layout_table(&header, &body_rows, state.width);
            state.emit(lines, start_line, end_line);
            state.consume_item();
        }
        Tag::TableHead
        | Tag::TableRow
        | Tag::TableCell
        | Tag::FootnoteDefinition(_)
        | Tag::HtmlBlock
        | Tag::MetadataBlock(_) => {
            // Powinny je zjeść własne ramki (tabela, blok kodu); luźne —
            // renderuj wnętrze bez otoczki.
            render_blocks(events, pos, state, line_of);
        }
        _ => {
            // Nieznany kontener (np. DefinitionList): pomiń całość, żeby nie
            // rozsynchronizować strumienia Start/End.
            skip_block(events, pos);
        }
    }
}

/// Pomija blok od bieżącej pozycji do pasującego `End` (liczy zagnieżdżenie).
fn skip_block(events: &[(Event<'_>, Range<usize>)], pos: &mut usize) {
    let mut depth = 1usize;
    while *pos < events.len() && depth > 0 {
        match &events[*pos].0 {
            Event::Start(_) => depth += 1,
            Event::End(_) => depth = depth.saturating_sub(1),
            _ => {}
        }
        *pos += 1;
    }
}

/// Dosłowny tekst (HTML blokowy): każda linia źródła osobnym wierszem.
fn literal_lines(text: &str) -> Vec<Line> {
    let mut out = Vec::new();
    for line in text.split('\n') {
        out.extend(wrap_segments(
            vec![(line.to_string(), body())],
            usize::MAX / 2,
            Vec::new(),
            Vec::new(),
        ));
    }
    out
}

// ── Inline ──────────────────────────────────────────────────────────────────

enum InlineSeg {
    Text(String, Style),
    Break,
}

struct LinkMark {
    dest: String,
    image: bool,
    start: usize,
}

/// Zbiera treść inline do końca bieżącego bloku (akapit, nagłówek, komórka).
fn collect_inline(
    events: &[(Event<'_>, Range<usize>)],
    pos: &mut usize,
    state: &mut State,
    base: Style,
    line_of: &dyn Fn(usize) -> usize,
) -> (Vec<InlineSeg>, usize) {
    let mut segs: Vec<InlineSeg> = Vec::new();
    let mut styles = vec![base];
    let mut links: Vec<LinkMark> = Vec::new();
    // Po granicy stylu nie sklejamy z poprzednim odcinkiem (etykieta linku
    // musi zostać osobnym spanem, żeby dostać podkreślenie).
    let mut barrier = true;
    let mut end_line = 0usize;
    if let Some(checkbox) = state.checkbox.take() {
        segs.push(InlineSeg::Text(checkbox, base));
    }
    while *pos < events.len() {
        let (event, range) = (events[*pos].0.clone(), events[*pos].1.clone());
        end_line = line_of(range.start);
        let top = styles.last().copied().unwrap_or(base);
        match event {
            Event::Text(text) => {
                *pos += 1;
                let content = text.into_string().replace('\n', " ");
                if !content.is_empty() {
                    if barrier {
                        segs.push(InlineSeg::Text(content, top));
                        barrier = false;
                    } else {
                        push_text(&mut segs, content, top);
                    }
                }
            }
            Event::Code(code) => {
                *pos += 1;
                let content = code.into_string().replace('\n', " ");
                segs.push(InlineSeg::Text(content, code_style()));
            }
            Event::InlineHtml(html) => {
                *pos += 1;
                segs.push(InlineSeg::Text(html.into_string(), top));
            }
            Event::InlineMath(math) => {
                *pos += 1;
                segs.push(InlineSeg::Text(format!("${}$", math.into_string()), top));
            }
            Event::DisplayMath(math) => {
                *pos += 1;
                segs.push(InlineSeg::Text(format!("$${}$$", math.into_string()), top));
            }
            Event::FootnoteReference(name) => {
                *pos += 1;
                segs.push(InlineSeg::Text(format!("[^{}]", name.into_string()), top));
            }
            Event::SoftBreak | Event::HardBreak => {
                *pos += 1;
                segs.push(InlineSeg::Break);
            }
            Event::TaskListMarker(checked) => {
                *pos += 1;
                segs.push(InlineSeg::Text(
                    if checked {
                        "[x] ".to_string()
                    } else {
                        "[ ] ".to_string()
                    },
                    top,
                ));
            }
            Event::Start(tag) => {
                if is_block_tag(&tag) {
                    break;
                }
                barrier = true;
                *pos += 1;
                match tag {
                    Tag::Strong => {
                        styles.push(top.add_modifier(Modifier::BOLD).fg(FG));
                    }
                    Tag::Emphasis => {
                        styles.push(italic());
                    }
                    Tag::Strikethrough => {
                        // Kontrakt: skreślenie zostaje dosłownym `~~tekstem~~`.
                        segs.push(InlineSeg::Text("~~".to_string(), top));
                        styles.push(top);
                    }
                    Tag::Link { dest_url, .. } => links.push(LinkMark {
                        dest: dest_url.into_string(),
                        image: false,
                        start: segs.len(),
                    }),
                    Tag::Image { dest_url, .. } => links.push(LinkMark {
                        dest: dest_url.into_string(),
                        image: true,
                        start: segs.len(),
                    }),
                    _ => {
                        styles.push(top);
                    }
                }
            }
            Event::End(end) => {
                if matches!(
                    end,
                    TagEnd::Paragraph | TagEnd::Heading(_) | TagEnd::TableCell
                ) {
                    *pos += 1;
                    break;
                }
                // Koniec kontenera blokowego: nie zjadamy — wraca do
                // `render_blocks` (ścisłe listy nie mają `Paragraph`, więc
                // `End(Item)` zastaje treść punktu).
                if is_container_end(&end) {
                    break;
                }
                *pos += 1;
                match end {
                    TagEnd::Link => {
                        if let Some(mark) = links.pop() {
                            barrier = true;
                            if !mark.image {
                                for seg in segs.iter_mut().skip(mark.start) {
                                    if let InlineSeg::Text(_, style) = seg {
                                        *style = style.add_modifier(Modifier::UNDERLINED);
                                    }
                                }
                                let label: String = segs[mark.start..]
                                    .iter()
                                    .filter_map(|seg| match seg {
                                        InlineSeg::Text(text, _) => Some(text.as_str()),
                                        InlineSeg::Break => None,
                                    })
                                    .collect();
                                // Autolink `<https://…>`: etykieta to adres,
                                // nie dublujemy `(adres)`.
                                if label != mark.dest {
                                    segs.push(InlineSeg::Text(format!(" ({})", mark.dest), dim()));
                                }
                            }
                        }
                    }
                    TagEnd::Image => {
                        if let Some(mark) = links.pop() {
                            barrier = true;
                            segs.push(InlineSeg::Text(format!(" ({})", mark.dest), dim()));
                        }
                    }
                    TagEnd::Strikethrough => {
                        barrier = true;
                        segs.push(InlineSeg::Text("~~".to_string(), top));
                        if styles.len() > 1 {
                            styles.pop();
                        }
                    }
                    _ => {
                        if styles.len() > 1 {
                            styles.pop();
                        }
                    }
                }
            }
            Event::Rule | Event::Html(_) => {
                break;
            }
        }
    }
    (segs, end_line)
}

fn is_block_tag(tag: &Tag<'_>) -> bool {
    matches!(
        tag,
        Tag::Paragraph
            | Tag::Heading { .. }
            | Tag::BlockQuote(_)
            | Tag::CodeBlock(_)
            | Tag::HtmlBlock
            | Tag::List(_)
            | Tag::Item
            | Tag::Table(_)
            | Tag::TableHead
            | Tag::TableRow
            | Tag::TableCell
            | Tag::FootnoteDefinition(_)
            | Tag::MetadataBlock(_)
    )
}

/// Koniec kontenera blokowego — `collect_inline` go nie zjada, wraca do
/// `render_blocks`. (Ścisłe listy nie mają `Paragraph`, więc `End(Item)`
/// zastaje treść punktu; bez tego kolektor łykałby następne punkty.)
fn is_container_end(end: &TagEnd) -> bool {
    matches!(
        end,
        TagEnd::Paragraph
            | TagEnd::Heading(_)
            | TagEnd::BlockQuote(_)
            | TagEnd::CodeBlock
            | TagEnd::HtmlBlock
            | TagEnd::List(_)
            | TagEnd::Item
            | TagEnd::Table
            | TagEnd::TableHead
            | TagEnd::TableRow
            | TagEnd::TableCell
            | TagEnd::FootnoteDefinition
            | TagEnd::MetadataBlock(_)
    )
}

/// Dokleja tekst do poprzedniego odcinka o tym samym stylu. Pulldown dzieli
/// tekst na osobne eventy (`"*"`, `"*"`, `"bez konca"`), a spacja między
/// odcinkami nie należy do źródła — sklejamy bez separatora, żeby
/// `**bez konca` nie zamieniło się w `* * bez konca`.
fn push_text(segs: &mut Vec<InlineSeg>, content: String, style: Style) {
    if let Some(InlineSeg::Text(last, last_style)) = segs.last_mut() {
        if *last_style == style {
            last.push_str(&content);
            return;
        }
    }
    segs.push(InlineSeg::Text(content, style));
}

/// Dzieli segmenty inline na grupy (twarde złamania ze źródła).
fn split_groups(segs: &[InlineSeg]) -> Vec<Vec<(String, Style)>> {
    let mut groups: Vec<Vec<(String, Style)>> = vec![Vec::new()];
    for seg in segs {
        match seg {
            InlineSeg::Text(text, style) => {
                if let Some(last) = groups.last_mut() {
                    last.push((text.clone(), *style));
                }
            }
            InlineSeg::Break => groups.push(Vec::new()),
        }
    }
    groups
}

/// Akapit z prefiksami listy/cytatu; `with_marker` znaczy, że to blok, który
/// może nieść punktor punktu (nagłówki i reszta też — flaga tylko dla
/// czytelności wywołań).
fn wrap_groups(segs: &[InlineSeg], state: &mut State, _with_marker: bool) -> Vec<Line> {
    let (first, next) = state.prefixes();
    let groups = split_groups(segs);
    let mut lines = Vec::new();
    for (index, group) in groups.into_iter().enumerate() {
        if index == 0 {
            lines.extend(wrap_segments(
                group,
                state.width,
                first.clone(),
                next.clone(),
            ));
        } else {
            lines.extend(wrap_segments(
                group,
                state.width,
                next.clone(),
                next.clone(),
            ));
        }
    }
    lines
}

// ── Blok kodu (syntect) ─────────────────────────────────────────────────────

fn syntect() -> &'static Syntect {
    static SYNTECT: OnceLock<Syntect> = OnceLock::new();
    SYNTECT.get_or_init(|| {
        Syntect::new(include_bytes!(
            "../../third_party/markdown/assets/tokyo-night.tmTheme"
        ))
    })
}

/// Aliasy znacznika info na tokeny two-face (`rs` → `rust`, `sh` → `bash`…).
fn syntax_for_token<'a>(syn: &'a Syntect, info: &str) -> Option<&'a SyntaxReference> {
    let token = info
        .split_whitespace()
        .next()
        .unwrap_or("")
        .to_ascii_lowercase();
    let token = match token.as_str() {
        "rs" => "rust",
        "sh" | "shell" | "zsh" | "console" => "bash",
        "py" => "python",
        "md" => "markdown",
        "jsonc" => "json",
        "yml" => "yaml",
        _ => token.as_str(),
    };
    if token.is_empty() {
        return None;
    }
    syn.find_syntax_by_token(token)
}

/// Zakres syntect → kolor palety `groknight`. Nieznane zakresy to zwykły tekst
/// (nigdy żaden kolor „spoza", nigdy panic).
fn scope_color(scopes: &str) -> Color {
    let scopes = scopes.to_ascii_lowercase();
    if scopes.contains("comment") {
        return COMMENT;
    }
    if scopes.contains("string") {
        return STRING;
    }
    if scopes.contains("constant.numeric") {
        return NUMBER;
    }
    if scopes.contains("constant.language") {
        return KEYWORD;
    }
    if scopes.contains("keyword") && !scopes.contains("operator") {
        return KEYWORD;
    }
    for scope in [
        "storage",
        "support",
        "entity.name.section",
        "entity.name.table",
        "markup.heading",
    ] {
        if scopes.contains(scope) {
            return KEYWORD;
        }
    }
    FG
}

/// Podświetlanie całego bloku z jednym `ParseState` (konstrukcje wielolinowe —
/// komentarze blokowe, stringi przez kilka linii — trzymają stan).
fn highlight_block(lang: &str, lines: &[String]) -> Vec<Vec<Span<'static>>> {
    let syn = syntect();
    let Some(syntax) = syntax_for_token(syn, lang) else {
        return lines
            .iter()
            .map(|line| vec![Span::styled(line.clone(), Style::default().fg(FG))])
            .collect();
    };
    let mut parser_state = ParseState::new(syntax);
    highlight_with_state(&syn.syntax_set, &mut parser_state, lines)
}

fn highlight_with_state(
    syntax_set: &SyntaxSet,
    parser_state: &mut ParseState,
    lines: &[String],
) -> Vec<Vec<Span<'static>>> {
    let mut out = Vec::with_capacity(lines.len());
    for line in lines {
        out.push(highlight_line(syntax_set, parser_state, line));
    }
    out
}

fn highlight_line(
    syntax_set: &SyntaxSet,
    parser_state: &mut ParseState,
    line: &str,
) -> Vec<Span<'static>> {
    let probed = format!("{line}\n");
    let Ok(ops) = parser_state.parse_line(&probed, syntax_set) else {
        return vec![Span::styled(line.to_string(), Style::default().fg(FG))];
    };
    let mut stack = ScopeStack::new();
    let mut spans: Vec<Span<'static>> = Vec::new();
    let mut last = 0usize;
    for (index, op) in ops {
        let index = index.min(probed.len());
        if index > last {
            let piece = probed.get(last..index).unwrap_or("");
            let piece = piece.strip_suffix('\n').unwrap_or(piece);
            if !piece.is_empty() {
                spans.push(Span::styled(
                    piece.to_string(),
                    Style::default().fg(scope_color(&stack.to_string())),
                ));
            }
            last = index;
        }
        let _ = stack.apply(&op);
    }
    if last < probed.len() {
        let piece = probed.get(last..).unwrap_or("");
        let piece = piece.strip_suffix('\n').unwrap_or(piece);
        if !piece.is_empty() {
            spans.push(Span::styled(
                piece.to_string(),
                Style::default().fg(scope_color(&stack.to_string())),
            ));
        }
    }
    if spans.is_empty() {
        spans.push(Span::styled(line.to_string(), Style::default().fg(FG)));
    }
    spans
}

fn code_rows(lines: &[String], lang: &str, width: usize) -> Vec<Line> {
    let mut out: Vec<Line> = Vec::new();
    let label = if lang.trim().is_empty() {
        String::new()
    } else {
        format!(" {} ", lang.trim())
    };
    let label_w = width_of(&label);
    let total = lines.len();
    let shown = total.min(CODE_MAX_LINES);
    let inner = width.saturating_sub(4).max(1);

    // Górna krawędź: `┌──────── rust ┐` (etykieta przy prawym narożniku).
    // Od T30 obie krawędzie zawsze — także poniżej 40 kolumn.
    let room = width.saturating_sub(2);
    let label_use = if label_w < room { label } else { String::new() };
    let mut top = String::from("\u{250C}");
    top.push_str(&"\u{2500}".repeat(room.saturating_sub(width_of(&label_use))));
    top.push_str(&label_use);
    top.push('\u{2510}');
    out.push(Line::plain(vec![Span::styled(top, frame_style())]));

    let highlighted = highlight_block(lang, &lines[..shown.min(lines.len())]);
    for (raw, spans) in lines.iter().take(shown).zip(highlighted.iter()) {
        let (visible, hidden) = clip_code_line(raw, inner);
        let mut row: Vec<Span<'static>> = vec![Span::styled("\u{2502} ", frame_style())];
        if visible == *raw {
            row.extend(spans.iter().cloned());
        } else {
            // Przycięty wiersz: tniemy podświetlone spany DOKŁADNIE do
            // szerokości treści (bez drugiego wielokropka — licznik ukrytych
            // znaków w sufiksie musi się zgadzać co do znaku).
            row.extend(cut_spans(spans, width_of(&visible)));
            if let Some(suffix) = hidden {
                row.push(Span::styled(suffix, frame_style()));
            }
        }
        let used: usize = row.iter().skip(1).map(|span| width_of(&span.content)).sum();
        if used < inner {
            row.push(Span::styled(spaces(inner - used), body()));
        }
        // Prawa krawędź zawsze — także gdy treść wypełnia ramkę co do znaku.
        row.push(Span::styled(" \u{2502}", frame_style()));
        out.push(Line::plain(row));
    }

    if total > shown {
        let more = format!(" \u{2026} ({} wiecej)", total - shown);
        let used = width_of(&more);
        out.push(Line::plain(vec![
            Span::styled("\u{2502} ", frame_style()),
            Span::styled(more.clone(), dim()),
            Span::styled(spaces(inner.saturating_sub(used)), body()),
            Span::styled(" \u{2502}", frame_style()),
        ]));
    }

    // Dolna krawędź: pełna szerokość.
    let mut bottom = String::from("\u{2514}");
    bottom.push_str(&"\u{2500}".repeat(width.saturating_sub(2)));
    bottom.push('\u{2518}');
    out.push(Line::plain(vec![Span::styled(bottom, frame_style())]));
    out
}

/// Linia kodu szersza niż `inner` jest ucinana z `…` i liczbą ukrytych znaków
/// (liczonych w znakach, nie kolumnach — jak dotąd).
fn clip_code_line(text: &str, inner: usize) -> (String, Option<String>) {
    if width_of(text) <= inner {
        return (text.to_string(), None);
    }
    let chars: Vec<char> = text.chars().collect();
    let mut prefix = vec![0usize; chars.len() + 1];
    for (index, ch) in chars.iter().enumerate() {
        prefix[index + 1] = prefix[index] + char_width(*ch);
    }
    let total = chars.len();
    for keep in (0..=total).rev() {
        let hidden = total - keep;
        let suffix = format!(" \u{2026} +{} znakow", hidden);
        if prefix[keep] + width_of(&suffix) <= inner {
            let head: String = chars[..keep].iter().collect();
            return (head, Some(suffix));
        }
    }
    // Wąska ramka: krótsza forma, a gdy i ta nie wchodzi — sam wielokropek.
    for keep in (0..=total).rev() {
        let hidden = total - keep;
        let suffix = format!(" \u{2026} +{}", hidden);
        if prefix[keep] + width_of(&suffix) <= inner {
            let head: String = chars[..keep].iter().collect();
            return (head, Some(suffix));
        }
    }
    (
        format!("{}\u{2026}", take_width(text, inner.saturating_sub(1))),
        None,
    )
}

// ── Tabela ──────────────────────────────────────────────────────────────────

/// Zbiera tabelę pulldown: (nagłówek, wiersze treści, linia końca bloku).
/// Trójka wektorów to wewnętrzny kształt tabeli — stąd `allow`, nie struct.
#[allow(clippy::type_complexity)]
fn collect_table(
    events: &[(Event<'_>, Range<usize>)],
    pos: &mut usize,
    state: &mut State,
    line_of: &dyn Fn(usize) -> usize,
    start_line: usize,
) -> (
    Vec<Vec<(String, Style)>>,
    Vec<Vec<Vec<(String, Style)>>>,
    usize,
) {
    let mut header: Vec<Vec<(String, Style)>> = Vec::new();
    let mut body_rows: Vec<Vec<Vec<(String, Style)>>> = Vec::new();
    let mut current: Vec<Vec<(String, Style)>> = Vec::new();
    let mut in_head = false;
    let mut end_line = start_line;
    let cell_base = |head: bool| {
        if head {
            Style::default().fg(FG).add_modifier(Modifier::BOLD)
        } else {
            body()
        }
    };
    while *pos < events.len() {
        let (event, range) = (events[*pos].0.clone(), events[*pos].1.clone());
        match event {
            Event::Start(Tag::TableHead) => {
                current.clear();
                in_head = true;
                *pos += 1;
            }
            // Komórki nagłówka wiszą bezpośrednio pod `TableHead` (bez
            // `TableRow`); wiersze treści mają własne `TableRow`.
            Event::Start(Tag::TableCell) => {
                *pos += 1;
                let (segs, _) = collect_inline(events, pos, state, cell_base(in_head), line_of);
                current.push(flatten_cell(&segs));
            }
            Event::Start(Tag::TableRow) => {
                *pos += 1;
                current.clear();
                while *pos < events.len() {
                    let (cell_event, _) = (events[*pos].0.clone(), events[*pos].1.clone());
                    match cell_event {
                        Event::Start(Tag::TableCell) => {
                            *pos += 1;
                            let (segs, _) =
                                collect_inline(events, pos, state, cell_base(in_head), line_of);
                            current.push(flatten_cell(&segs));
                        }
                        Event::End(_) => {
                            *pos += 1;
                            break;
                        }
                        Event::Start(_) => {
                            skip_block(events, pos);
                        }
                        _ => {
                            *pos += 1;
                        }
                    }
                }
                body_rows.push(std::mem::take(&mut current));
            }
            Event::End(TagEnd::TableHead) => {
                header = std::mem::take(&mut current);
                in_head = false;
                *pos += 1;
            }
            Event::End(TagEnd::Table) => {
                end_line = line_of(range.start);
                *pos += 1;
                break;
            }
            Event::End(_) => {
                *pos += 1;
            }
            Event::Start(_) => {
                skip_block(events, pos);
            }
            _ => {
                *pos += 1;
            }
        }
    }
    (header, body_rows, end_line)
}

/// Spłaszcza segmenty komórki: złamania stają się spacjami.
fn flatten_cell(segs: &[InlineSeg]) -> Vec<(String, Style)> {
    let mut out = Vec::new();
    for seg in segs {
        match seg {
            InlineSeg::Text(text, style) => out.push((text.clone(), *style)),
            InlineSeg::Break => out.push((String::from(" "), body())),
        }
    }
    out
}

/// Siatka `│` z ZAWIJANIEM treści komórek (T30, defekt P1): kolumna dostaje
/// budżet z naturalnych szerokości, komórka łamie się na tyle wierszy
/// fizycznych, ile potrzebuje. Prawa krawędź zawsze w ekranie.
fn layout_table(
    header: &[Vec<(String, Style)>],
    body_rows: &[Vec<Vec<(String, Style)>>],
    width: usize,
) -> Vec<Line> {
    let cols = header
        .len()
        .max(body_rows.iter().map(|row| row.len()).max().unwrap_or(0))
        .max(1);
    let mut head = header.to_vec();
    while head.len() < cols {
        head.push(Vec::new());
    }
    let mut rows: Vec<Vec<Vec<(String, Style)>>> = Vec::new();
    rows.push(head);
    for row in body_rows {
        let mut padded = row.clone();
        while padded.len() < cols {
            padded.push(Vec::new());
        }
        rows.push(padded);
    }
    if rows.iter().all(|row| {
        row.iter()
            .all(|cell| cell.iter().all(|(text, _)| text.trim().is_empty()))
    }) {
        return Vec::new();
    }

    let natural: Vec<usize> = (0..cols)
        .map(|col| {
            rows.iter()
                .map(|row| {
                    let joined: String = row[col]
                        .iter()
                        .map(|(text, _)| text.as_str())
                        .collect::<Vec<_>>()
                        .join("");
                    width_of(&joined.split_whitespace().collect::<Vec<_>>().join(" "))
                })
                .max()
                .unwrap_or(1)
                .max(1)
        })
        .collect();
    let mut budgets = natural.clone();
    // Cała tabela: `│` + po `" " + cell + " │"` na kolumnę.
    let mut total: usize = 1 + budgets.iter().map(|w| w + 3).sum::<usize>();
    while total > width {
        let widest = budgets
            .iter()
            .enumerate()
            .max_by_key(|(_, w)| **w)
            .map(|(i, _)| i)
            .unwrap_or(0);
        if budgets[widest] <= 1 {
            break;
        }
        budgets[widest] -= 1;
        total -= 1;
    }

    // Każdą komórkę łamiemy niezależnie; wiersz ma tyle linii fizycznych, ile
    // potrzebuje najwyższa komórka.
    let wrapped: Vec<Vec<Vec<Vec<Span<'static>>>>> = rows
        .iter()
        .map(|row| {
            row.iter()
                .enumerate()
                .map(|(col, cell)| {
                    let lines =
                        wrap_segments(cell.clone(), budgets[col].max(1), Vec::new(), Vec::new());
                    lines.into_iter().map(|line| line.spans).collect()
                })
                .collect()
        })
        .collect();

    let mut out: Vec<Line> = Vec::new();
    for (index, row) in wrapped.iter().enumerate() {
        let height = row.iter().map(|cell| cell.len()).max().unwrap_or(1).max(1);
        for line_index in 0..height {
            let mut spans: Vec<Span<'static>> = vec![Span::styled("\u{2502}", frame_style())];
            for (col, cell) in row.iter().enumerate() {
                let budget = budgets[col].max(1);
                let cell_line: &[Span<'static>] = cell
                    .get(line_index)
                    .map(|line| line.as_slice())
                    .unwrap_or(&[]);
                let used: usize = cell_line.iter().map(|span| width_of(&span.content)).sum();
                spans.push(Span::styled(" ", body()));
                spans.extend(cell_line.iter().cloned());
                if used < budget {
                    spans.push(Span::styled(spaces(budget - used), body()));
                }
                spans.push(Span::styled(" \u{2502}", frame_style()));
            }
            // Przy skrajnie wąskim oknie nawet minima nie wchodzą — wtedy cały
            // wiersz przycinamy, zamiast wyjść za ekran.
            out.push(Line::plain(clip_spans(&spans, width)));
        }
        if index == 0 {
            let mut rule = String::from("\u{251C}");
            for (col, budget) in budgets.iter().enumerate() {
                if col > 0 {
                    rule.push('\u{253C}');
                }
                rule.push_str(&"\u{2500}".repeat(budget + 2));
            }
            rule.push('\u{2524}');
            out.push(Line::plain(clip_spans(
                &[Span::styled(rule, frame_style())],
                width,
            )));
        }
    }
    out
}

/// Tnie spany DOKŁADNIE do `max` kolumn (bez wielokropka) — do wierszy kodu,
/// gdzie licznik ukrytych znaków idzie w osobnym sufiksie.
fn cut_spans(spans: &[Span<'static>], max: usize) -> Vec<Span<'static>> {
    let mut out: Vec<Span<'static>> = Vec::new();
    let mut used = 0usize;
    for span in spans {
        if used >= max {
            break;
        }
        let text = span.content.to_string();
        let count = width_of(&text);
        if used + count <= max {
            out.push(Span::styled(text, span.style));
            used += count;
            continue;
        }
        let keep = take_width(&text, max - used);
        if !keep.is_empty() {
            out.push(Span::styled(keep, span.style));
        }
        break;
    }
    out
}

fn clip_spans(spans: &[Span<'static>], max: usize) -> Vec<Span<'static>> {
    let mut out: Vec<Span<'static>> = Vec::new();
    let mut used = 0usize;
    for span in spans {
        if used >= max {
            break;
        }
        let text = span.content.to_string();
        let count = width_of(&text);
        if used + count <= max {
            out.push(Span::styled(text, span.style));
            used += count;
            continue;
        }
        let room = max.saturating_sub(used);
        if room == 0 {
            break;
        }
        let mut keep = take_width(&text, room.saturating_sub(1));
        keep.push('\u{2026}');
        out.push(Span::styled(keep, span.style));
        used = max;
    }
    if out.is_empty() {
        out.push(Span::styled(String::new(), body()));
    }
    out
}

// ── Zawijanie z zachowaniem stylów ──────────────────────────────────────────

fn wrap_segments(
    segments: Vec<(String, Style)>,
    width: usize,
    first: Vec<Span<'static>>,
    next: Vec<Span<'static>>,
) -> Vec<Line> {
    struct Word {
        text: String,
        style: Style,
    }
    // Słowa bez spacji; spacje wstawiamy sami, więc ciągi spacji w źródle
    // nie rozjeżdżają wiersza.
    let mut words: Vec<Word> = Vec::new();
    for (text, style) in segments {
        let mut buf = String::new();
        for ch in text.chars() {
            if ch == ' ' || ch == '\t' || ch == '\u{00A0}' {
                if !buf.is_empty() {
                    words.push(Word {
                        text: std::mem::take(&mut buf),
                        style,
                    });
                }
            } else {
                buf.push(ch);
            }
        }
        if !buf.is_empty() {
            words.push(Word { text: buf, style });
        }
    }

    let mut out: Vec<Line> = Vec::new();
    let mut spans: Vec<Span<'static>> = first.clone();
    let mut used = 0usize;
    let mut avail = width.saturating_sub(span_width(&first)).max(1);
    let mut empty = true;
    for word in words {
        let word_w = width_of(&word.text);
        if !empty && used > 0 && used + 1 + word_w > avail {
            out.push(Line::plain(spans));
            spans = next.clone();
            avail = width.saturating_sub(span_width(&next)).max(1);
            used = 0;
            empty = true;
        }
        if word_w > avail && used == 0 {
            // Za długie słowo: tniemy po szerokości ekranowej (CJK/emoji).
            let mut piece = String::new();
            let mut piece_w = 0usize;
            for ch in word.text.chars() {
                let cw = char_width(ch);
                if piece_w + cw > avail && !piece.is_empty() {
                    spans.push(Span::styled(std::mem::take(&mut piece), word.style));
                    out.push(Line::plain(std::mem::replace(&mut spans, next.clone())));
                    avail = width.saturating_sub(span_width(&next)).max(1);
                    piece_w = 0;
                }
                piece.push(ch);
                piece_w += cw;
            }
            if !piece.is_empty() || empty {
                spans.push(Span::styled(piece, word.style));
                used = piece_w;
                empty = false;
            }
            continue;
        }
        if used > 0 {
            // Sklejamy słowa o tym samym stylu: `` `cargo test` `` ma zostać
            // jednym odcinkiem z tłem, a nie dwoma rozdzielonymi spacją.
            let merged = spans
                .last()
                .map(|last| last.style == word.style)
                .unwrap_or(false);
            if merged {
                if let Some(last) = spans.last_mut() {
                    let mut joined = last.content.to_string();
                    joined.push(' ');
                    joined.push_str(&word.text);
                    *last = Span::styled(joined, word.style);
                }
            } else {
                spans.push(Span::styled(" ", body()));
                spans.push(Span::styled(word.text, word.style));
            }
            used += 1;
        } else {
            spans.push(Span::styled(word.text, word.style));
        }
        used += word_w;
        empty = false;
    }
    if !empty || out.is_empty() {
        out.push(Line::plain(spans));
    }
    out
}

fn span_width(spans: &[Span<'static>]) -> usize {
    spans.iter().map(|span| width_of(&span.content)).sum()
}

// ── Cache ───────────────────────────────────────────────────────────────────

/// Klucz pamięci: (tekst, szerokość, głębokość listy) → gotowe linie.
type CacheKey = (u64, usize, usize);
type CacheMap = HashMap<CacheKey, Rc<Vec<Line>>>;

/// Pamięć ostatnio wyrenderowanych bloków: klucz to (tekst, szerokość).
/// Streaming dopisuje tekst do ostatniego bloku, więc zmienia się tylko jeden
/// klucz — pozostałe bloki są brane z pamięci, bez ponownego parsowania.
///
/// T33: eksmisja LRU zamiast czyszczenia całości po 64 blokach. Długa sesja
/// (kilkadziesiąt bloków Thought + narzędzia) nie wyrzucała gorących wpisów
/// przy każdym przepełnieniu — teraz wypada tylko najstarszy, a limit to 256.
pub struct Cache {
    map: RefCell<CacheMap>,
    /// Kolejność użycia (przód = najstarszy) do eksmisji LRU.
    order: RefCell<VecDeque<CacheKey>>,
    /// Ile razy renderer naprawdę parsował tekst (testy i diagnoza kosztu).
    parses: Cell<usize>,
    hits: Cell<usize>,
}

/// Najwięcej bloków w pamięci (T33: było 64 z czyszczeniem całości).
pub const CACHE_MAX_BLOCKS: usize = 256;

impl Default for Cache {
    fn default() -> Self {
        Cache::new()
    }
}

impl Cache {
    pub fn new() -> Cache {
        Cache {
            map: RefCell::new(HashMap::new()),
            order: RefCell::new(VecDeque::new()),
            parses: Cell::new(0),
            hits: Cell::new(0),
        }
    }

    pub fn get(&self, text: &str, width: usize) -> Rc<Vec<Line>> {
        let key = (fingerprint(text), text.len(), width);
        if let Some(hit) = self.map.borrow().get(&key) {
            self.hits.set(self.hits.get() + 1);
            // Trafienie odświeża pozycję LRU — gorący Thought nie wypada.
            let mut order = self.order.borrow_mut();
            if let Some(pos) = order.iter().position(|k| k == &key) {
                order.remove(pos);
            }
            order.push_back(key);
            return hit.clone();
        }
        let rendered = Rc::new(render(text, width));
        self.parses.set(self.parses.get() + 1);
        let mut map = self.map.borrow_mut();
        let mut order = self.order.borrow_mut();
        while map.len() >= CACHE_MAX_BLOCKS {
            if let Some(old) = order.pop_front() {
                map.remove(&old);
            } else {
                break;
            }
        }
        map.insert(key, rendered.clone());
        order.push_back(key);
        rendered
    }

    #[cfg_attr(not(test), allow(dead_code))]
    pub fn parses(&self) -> usize {
        self.parses.get()
    }

    #[cfg_attr(not(test), allow(dead_code))]
    pub fn hits(&self) -> usize {
        self.hits.get()
    }
}

#[cfg(test)]
mod tests;

fn fingerprint(text: &str) -> u64 {
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    text.hash(&mut hasher);
    hasher.finish()
}
