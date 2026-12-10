//! Smoke-test vendoringu grok-build (G71): przepuszcza przykladowy markdown
//! (naglowek, kod z jezykiem, tabela, link) przez vendored `xai-grok-markdown`.
//! Bez podpinania pod TUI, bez zmian zachowania — tylko dowod, ze klocek
//! kompiluje sie i renderuje w drzewie ArndtAi.

use xai_grok_markdown::{render_markdown_ratatui_full, MarkdownStyle};

#[test]
fn vendored_markdown_renders_heading_code_table_link() {
    let md = "# Tytul\n\n```rust\nfn main() {}\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[link](https://example.com)\n";
    let (out, _checkpoint) = render_markdown_ratatui_full(md, MarkdownStyle::default(), true, None);
    assert!(
        !out.lines.is_empty(),
        "renderer nie wyprodukowal zadnej linii"
    );
    let text: String = out
        .lines
        .iter()
        .flat_map(|l| l.spans.iter().map(|s| s.content.as_ref().to_owned()))
        .collect::<Vec<_>>()
        .join("\n");
    assert!(text.contains("Tytul"), "naglowek zgubiony: {text:?}");
    assert!(text.contains("main"), "kod zgubiony: {text:?}");
    assert!(
        !out.hyperlinks.is_empty(),
        "link nie wykryty jako hyperlink"
    );
}
