"""Check offsets by slicing the files a downstream marker will edit."""

import json

import pytest

from arxitex import Parser


def parse(path, **options):
    parser = Parser(method="regex", source_spans=True, **options)
    return parser.parse(path=path)


def test_original_offsets_and_repeated_occurrences(tmp_path):
    text = r"""\documentclass{article}
\newtheorem{lemma}{Lemma}
\newcommand{\helper}{\ref{first}}
\begin{document}
% A comment containing \ref{ignored}.
\begin{lemma}\label{first}A useful result.\end{lemma}
\begin{comment}This \ref{ignored} is hidden.
\end{comment}
\begin{lemma}[After \ref{first}]A consequence of \ref{first}.\end{lemma}
\begin{proof}A π and 𐐀, then \helper. % \ref{ignored}
Use \ref{first} and again \ref{first}% trailing comment
to finish.\end{proof}
\end{document}""".replace("\n", "\r\n")
    path = tmp_path / "paper.tex"
    path.write_bytes(text.encode())
    result = parse(path, dependencies=True, context=10)
    first, second = result.statements
    assert first.proof_source is None
    assert [r.origin for r in second.source.references] == ["note", "body"]
    span = second.source.span
    assert text[span.start:span.end] == (
        r"\begin{lemma}[After \ref{first}]A consequence of \ref{first}.\end{lemma}"
    )
    proof = second.proof_source
    assert proof.span.start == text.index(r"\begin{proof}")
    assert proof.span.end == text.index(r"\end{proof}") + len(r"\end{proof}")
    refs = proof.references
    command = r"\ref{first}"
    assert [r.start for r in refs] == [
        text.index(command, text.index("Use ")), text.rindex(command),
    ]
    assert all(r.file == "paper.tex" and text[r.start:r.end] == command for r in refs)
    assert [r.labels for r in refs] == [["first"], ["first"]]
    assert second.proof.count(command) == 3  # Includes the expanded macro.
    assert len([d for d in result.dependencies if d.origin == "proof"]) == 1
    assert json.loads(second.model_dump_json())["proof_source"] == proof.model_dump()


def test_deferred_proof_and_inline_inputs(tmp_path):
    main = tmp_path / "chosen.tex"
    main.write_text(r"""\documentclass{article}
\newtheorem{lemma}{Lemma}
\begin{document}
\begin{lemma}\label{one}The first result.\end{lemma}
\begin{lemma}\label{two}Another result.\end{lemma}
\include{parts/proofs}
\end{document}""")
    parts = tmp_path / "parts"
    parts.mkdir()
    proof = r"""\begin{proof}[Proof of \ref{one}]
Apply \input{step} then \ref{two}.\end{proof}"""
    (parts / "proofs.tex").write_text(proof, newline="")
    step = r"\Cref{two, missing}"
    (parts / "step.tex").write_text(step)
    first, second = parse(main, focus="statements").statements
    assert second.proof_source is None
    source = first.proof_source
    assert source.span.file == "parts/proofs.tex"
    assert proof[source.span.start:source.span.end] == proof
    assert [(r.file, r.labels, r.origin) for r in source.references] == [
        ("parts/proofs.tex", ["one"], "note"),
        ("parts/step.tex", ["two", "missing"], "body"),
        ("parts/proofs.tex", ["two"], "body"),
    ]
    _, inside, after = source.references
    assert step[inside.start:inside.end] == step
    assert proof[after.start:after.end] == r"\ref{two}"


def test_nested_proof_owns_its_references(tmp_path):
    main = tmp_path / "main.tex"
    main.write_text(r"""\documentclass{article}
\newtheorem{lemma}{Lemma}
\begin{document}
\begin{lemma}The outer result.\end{lemma}
\begin{proof}Use \ref{a}.
  \begin{lemma}A nested result by \ref{b}.\end{lemma}
  \begin{proof}Apply \ref{c}.\end{proof}
Then apply \ref{d}.\end{proof}
\end{document}""")
    outer, inner = parse(tmp_path).statements
    assert [r.labels for r in outer.proof_source.references] == [["a"], ["d"]]
    assert [r.labels for r in inner.source.references] == [["b"]]
    assert [r.labels for r in inner.proof_source.references] == [["c"]]


def test_cross_file_environment_keeps_individual_commands(tmp_path):
    (tmp_path / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\begin{lemma}Start with \ref{one}.
\input{end}
\end{document}""")
    (tmp_path / "end.tex").write_text(r"Then use \ref{two}.\end{lemma}")
    statement, = parse(tmp_path).statements
    assert statement.source.span is None
    assert [r.file for r in statement.source.references] == ["main.tex", "end.tex"]


def test_opt_in_and_method_guard(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text(r"\begin{lemma}A complete result.\end{lemma}")
    statement, = Parser(method="regex").parse(path=path).statements
    assert "source" not in statement.model_dump()
    assert "proof_source" not in statement.model_dump()
    with pytest.raises(ValueError, match="regex"):
        Parser(method="tex", source_spans=True)


def test_link_commands_and_subclaim_suffix(tmp_path):
    text = r"""\begin{lemma}
    By \ref*{a}(ii) and \hyperref[b]{the \emph{other} result}.
    See \href{https://example.org}{source}.
    \end{lemma}"""
    (tmp_path / "main.tex").write_text(text, newline="")
    statement, = parse(tmp_path).statements
    refs = statement.source.references
    assert [text[r.start:r.end] for r in refs] == [
        r"\ref*{a}", r"\hyperref[b]{the \emph{other} result}",
    ]
