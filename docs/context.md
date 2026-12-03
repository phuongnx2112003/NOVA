# NOVA v1.3 — Advanced Context Engineering

## Retrieval pipeline

NOVA scans eligible paths present in HEAD, reading their current working-copy text, using the existing size, file-count and secret heuristics. New/untracked paths are not automatically retrieved. Python source is parsed with the standard library ast module, without importing or executing code. JavaScript/TypeScript source uses single-line declaration and relative static import/export patterns (not a parser). Other languages and invalid Python files fall back to lexical search.

The engine indexes class/function names and Python line ranges; JS/TS declaration positions are approximate. It resolves local Python absolute/relative imports (including conventional src layout) and unambiguous JS/TS relative file imports. Ambiguous and unresolved edges are omitted. Edges connect files, not individual method calls. Dynamic imports, aliases, package exports, tsconfig paths, dependency injection and runtime behavior are not modeled. No Java/C# AST is included.

Ranking combines lexical path/content terms and symbol-name overlap, including camelCase and snake_case splitting. It reserves at most two file slots for one-hop import neighbors of the three strongest direct matches that would otherwise be absent. Each excerpt preserves line numbers. When a matching symbol is available, the excerpt starts at its declaration; otherwise the previous lexical excerpt heuristic is used. Shorter excerpts are attempted when the UTF-8 budget is tight. This is deterministic excerpt compression, not an LLM-generated summary.

The parser cache retains at most 128 source/parser entries in process memory and keys them by exact source content. Modified source is reparsed; unchanged source can reuse parse results across calls in the same process. Scanning and graph resolution still run each time. No persistent index or cross-process cache, no vector database or semantic embeddings.

## Inspect locally

    nova symbols ProductService
    nova symbols search --limit 20
    nova impact src/services/product.py
    nova context "Refactor product search" --role planner
    nova context "Refactor product search" --role builder --budget 8000 --show-text

Use actual paths and symbols from your own repository. The symbol/impact commands return metadata, not full source text. They make no model calls and do not modify the checkout. Metadata can still contain confidential identifiers and paths. The context preview defaults to metadata; --show-text reveals excerpts. The same retrieval is used automatically by the existing runtime for Planner and Builder. Reviewer receives no automatic source excerpts and no source scan, preserving existing role separation.

## Limits and verification

Existing bounds: 240 candidate files per scan, 32 KiB per source file, 2 MB of read source, default 12,000 supplemental bytes and maximum 48,000. Zero budget disables all retrieval. Each parsed file has capped symbols and import entries; graph may omit edges. The scan_limited flag indicates candidate/byte scan truncation, not completeness. Secret detection is heuristic, and code data remains untrusted. No exact tokenizer budget, complete call graph, semantic understanding or measured token savings are claimed. Confirm important references with native tooling and run regression tests.
