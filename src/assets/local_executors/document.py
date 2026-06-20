from __future__ import annotations

import hashlib
import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Optional
from xml.etree import ElementTree

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.common import (
    build_output_path,
    normalize_extension_list,
    optional_text,
    positive_int,
    required_bool,
    required_raw_text,
    required_text,
    required_text_list,
    resolve_local_input_path,
)
from src.assets.local_executors.contracts import LocalProcessingOutput


class DocumentTextExtractExecutor:
    def execute(
        self,
        *,
        asset: Dict[str, Any],
        job: Dict[str, Any],
        binding: Dict[str, Any],
        output_dir: Path,
    ) -> LocalProcessingOutput:
        source_path = resolve_local_input_path(asset.get("uri"))
        input_bytes = source_path.read_bytes()
        max_input_bytes = positive_int(
            binding.get("max_input_bytes"),
            "max_input_bytes",
        )
        if len(input_bytes) > max_input_bytes:
            raise AssetValidationError(
                "Input document exceeds local executor size limit."
            )

        encoding = required_text(binding.get("encoding"), "document encoding")
        read_errors = required_text(
            binding.get("read_errors"),
            "document read_errors",
        )
        html_extensions = required_text_list(
            binding.get("html_extensions"),
            "html_extensions",
        )
        plain_text_extensions = required_text_list(
            binding.get("plain_text_extensions"),
            "plain_text_extensions",
        )
        docx_extensions = required_text_list(
            binding.get("docx_extensions"),
            "docx_extensions",
        )
        docx_document_xml_path = required_text(
            binding.get("docx_document_xml_path"),
            "docx_document_xml_path",
        )
        pdf_extensions = required_text_list(
            binding.get("pdf_extensions"),
            "pdf_extensions",
        )
        pdf_backend = required_text(binding.get("pdf_backend"), "pdf_backend")
        pdf_page_separator = required_raw_text(
            binding.get("pdf_page_separator"),
            "pdf_page_separator",
        )
        pdf_max_pages = positive_int(
            binding.get("pdf_max_pages"),
            "pdf_max_pages",
        )
        ignored_html_tags = required_text_list(
            binding.get("ignored_html_tags"),
            "ignored_html_tags",
        )
        html_block_tags = required_text_list(
            binding.get("html_block_tags"),
            "html_block_tags",
        )
        strip_html_tags = required_bool(
            binding.get("strip_html_tags"),
            "strip_html_tags",
        )
        trim_lines = required_bool(binding.get("trim_lines"), "trim_lines")
        collapse_blank_lines = required_bool(
            binding.get("collapse_blank_lines"),
            "collapse_blank_lines",
        )
        ensure_trailing_newline = required_bool(
            binding.get("ensure_trailing_newline"),
            "ensure_trailing_newline",
        )

        suffix = source_path.suffix.lower()
        normalized_html_extensions = normalize_extension_list(html_extensions)
        normalized_plain_text_extensions = normalize_extension_list(
            plain_text_extensions
        )
        normalized_docx_extensions = normalize_extension_list(docx_extensions)
        normalized_pdf_extensions = normalize_extension_list(pdf_extensions)
        format_metrics: Dict[str, Any] = {}
        if suffix in normalized_html_extensions:
            source_format = "html"
            text = input_bytes.decode(encoding, errors=read_errors)
            extracted_text = (
                _extract_html_text(
                    text,
                    ignored_tags=ignored_html_tags,
                    block_tags=html_block_tags,
                )
                if strip_html_tags
                else text
            )
        elif suffix in normalized_plain_text_extensions:
            source_format = "plain_text"
            extracted_text = input_bytes.decode(encoding, errors=read_errors)
        elif suffix in normalized_docx_extensions:
            source_format = "docx"
            extracted_text = _extract_docx_text(
                input_bytes,
                document_xml_path=docx_document_xml_path,
            )
        elif suffix in normalized_pdf_extensions:
            source_format = "pdf"
            extracted_text, page_count = _extract_pdf_text(
                input_bytes,
                backend=pdf_backend,
                page_separator=pdf_page_separator,
                max_pages=pdf_max_pages,
            )
            format_metrics["page_count"] = page_count
        else:
            raise AssetValidationError(
                f"Unsupported document extension '{suffix}' for local text extraction."
            )

        output_text = _normalize_extracted_document_text(
            extracted_text,
            trim_lines=trim_lines,
            collapse_blank_lines=collapse_blank_lines,
        )
        if ensure_trailing_newline and output_text and not output_text.endswith("\n"):
            output_text = f"{output_text}\n"

        output_path = build_output_path(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
        )
        output_bytes = output_text.encode(encoding)
        output_path.write_bytes(output_bytes)
        checksum = hashlib.sha256(output_bytes).hexdigest()
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")
        return LocalProcessingOutput(
            name=output_path.name,
            uri=str(output_path),
            modality=required_text(binding.get("output_modality"), "output_modality"),
            mime_type=optional_text(binding.get("output_mime_type")),
            checksum=checksum,
            size_bytes=len(output_bytes),
            metadata={
                metadata_key: {
                    "executor": binding["kind"],
                    "job_id": job.get("job_id"),
                    "source_asset_id": asset.get("asset_id"),
                    "source_extension": suffix,
                    "source_format": source_format,
                },
            },
            metrics={
                "input_size_bytes": len(input_bytes),
                "output_size_bytes": len(output_bytes),
                "character_count": len(output_text),
                "line_count": len(output_text.splitlines()),
                **format_metrics,
            },
        )


class _DocumentTextHtmlParser(HTMLParser):
    def __init__(self, *, ignored_tags: list[str], block_tags: list[str]):
        super().__init__(convert_charrefs=True)
        self.ignored_tags = {tag.lower() for tag in ignored_tags}
        self.block_tags = {tag.lower() for tag in block_tags}
        self.ignore_depth = 0
        self.parts: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, Optional[str]]],
    ) -> None:
        normalized_tag = tag.lower()
        if normalized_tag in self.ignored_tags:
            self.ignore_depth += 1
            return
        if self.ignore_depth == 0 and normalized_tag in self.block_tags:
            self._append_break()

    def handle_endtag(self, tag: str) -> None:
        normalized_tag = tag.lower()
        if normalized_tag in self.ignored_tags and self.ignore_depth > 0:
            self.ignore_depth -= 1
            return
        if self.ignore_depth == 0 and normalized_tag in self.block_tags:
            self._append_break()

    def handle_data(self, data: str) -> None:
        if self.ignore_depth > 0:
            return
        text = _collapse_inline_whitespace(data)
        if not text:
            return
        if (
            self.parts
            and self.parts[-1] != "\n"
            and not self.parts[-1].endswith(" ")
        ):
            self.parts.append(" ")
        self.parts.append(text)

    def _append_break(self) -> None:
        if not self.parts or self.parts[-1] != "\n":
            self.parts.append("\n")

    def get_text(self) -> str:
        return "".join(self.parts)


def _extract_html_text(
    text: str,
    *,
    ignored_tags: list[str],
    block_tags: list[str],
) -> str:
    parser = _DocumentTextHtmlParser(
        ignored_tags=ignored_tags,
        block_tags=block_tags,
    )
    parser.feed(text)
    parser.close()
    return parser.get_text()


def _extract_docx_text(input_bytes: bytes, *, document_xml_path: str) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(input_bytes)) as archive:
            try:
                document_xml = archive.read(document_xml_path)
            except KeyError as exc:
                raise AssetValidationError(
                    f"DOCX document part '{document_xml_path}' was not found."
                ) from exc
    except zipfile.BadZipFile as exc:
        raise AssetValidationError("DOCX document is not a valid zip package.") from exc

    try:
        root = ElementTree.fromstring(document_xml)
    except ElementTree.ParseError as exc:
        raise AssetValidationError("DOCX document XML could not be parsed.") from exc

    paragraphs: list[str] = []
    for paragraph in root.iter():
        if _xml_local_name(paragraph.tag) != "p":
            continue
        text = _extract_docx_paragraph_text(paragraph)
        if text.strip():
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _extract_pdf_text(
    input_bytes: bytes,
    *,
    backend: str,
    page_separator: str,
    max_pages: int,
) -> tuple[str, int]:
    normalized_backend = backend.strip().lower()
    if normalized_backend != "pypdf":
        raise AssetValidationError(
            f"Unsupported PDF extraction backend '{backend}'."
        )

    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise RuntimeError(
            "PDF text extraction requires the configured pypdf dependency."
        ) from exc

    try:
        reader = PdfReader(io.BytesIO(input_bytes))
    except PdfReadError as exc:
        raise AssetValidationError("PDF document could not be parsed.") from exc

    if reader.is_encrypted:
        raise AssetValidationError("Encrypted PDF documents are not supported.")

    page_count = len(reader.pages)
    if page_count > max_pages:
        raise AssetValidationError(
            f"PDF document exceeds configured page limit ({max_pages})."
        )

    pages: list[str] = []
    try:
        for page in reader.pages:
            pages.append(page.extract_text() or "")
    except PdfReadError as exc:
        raise AssetValidationError(
            "PDF document text could not be extracted."
        ) from exc
    return page_separator.join(pages), page_count


def _extract_docx_paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        local_name = _xml_local_name(node.tag)
        if local_name == "t" and node.text:
            parts.append(node.text)
        elif local_name == "tab":
            parts.append("\t")
        elif local_name == "br":
            parts.append("\n")
    return "".join(parts)


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _collapse_inline_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\xa0", " ")).strip()


def _normalize_extracted_document_text(
    text: str,
    *,
    trim_lines: bool,
    collapse_blank_lines: bool,
) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if trim_lines:
        lines = [line.strip() for line in lines]
    if collapse_blank_lines:
        lines = [line for line in lines if line.strip()]
    return "\n".join(lines)
