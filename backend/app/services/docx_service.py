"""Servicio de inspección y generación de documentos Word (.docx)."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from datetime import date, datetime
from pathlib import Path

from docxtpl import DocxTemplate
from lxml import etree

from ..config import FieldMappingConfig


class TemplateInspectionResult:
    """Resultado de comparar variables de la plantilla .docx contra field_mapping.json."""

    def __init__(
        self,
        template_exists: bool,
        template_path: Path,
        template_variables: list[str],
        mapped_variables: list[str],
    ) -> None:
        self.template_exists = template_exists
        self.template_path = template_path
        self.template_variables = sorted(template_variables)
        self.mapped_variables = sorted(mapped_variables)

        tpl_set = set(self.template_variables)
        map_set = set(self.mapped_variables)
        # Variables reservadas generadas automáticamente además del mapeo
        auto_vars = {"fecha_generacion"}
        self.unmapped_template_variables = sorted(tpl_set - map_set - auto_vars)
        self.unused_mapping_variables = sorted(map_set - tpl_set)

    def _with_computed(self, unmapped: list[str], unused: list[str]) -> "TemplateInspectionResult":
        self.unmapped_template_variables = unmapped
        self.unused_mapping_variables = unused
        return self


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}
MONTHS_ES = [
    "",
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def _normalize_placeholder(name: str) -> str:
    cleaned = unicodedata.normalize("NFKD", name)
    cleaned = "".join(ch for ch in cleaned if not unicodedata.combining(ch))
    cleaned = cleaned.replace("«", "").replace("»", "")
    cleaned = cleaned.strip().strip(" ,.;:")
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned.lower()


def _parse_input_date(value: str) -> date | datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw[:19], fmt) if "T" in fmt or " " in fmt else datetime.strptime(raw, fmt)
        except ValueError:
            continue
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _format_spanish_long_date(value: str) -> str:
    raw = (value or "").strip()
    dt = _parse_input_date(raw)
    if dt is None:
        return raw
    return f"{MONTHS_ES[dt.month].capitalize()} {dt.day}, {dt.year}"


def _format_spanish_del_date(value: str) -> str:
    raw = (value or "").strip()
    dt = _parse_input_date(raw)
    if dt is None:
        return raw
    return f"{dt.day} de {MONTHS_ES[dt.month]} del {dt.year}"


def _format_spanish_comma_date(value: str) -> str:
    raw = (value or "").strip()
    dt = _parse_input_date(raw)
    if dt is None:
        return raw
    return f"{dt.day} de {MONTHS_ES[dt.month]}, {dt.year}"


class DocxGeneratorService:
    """Renderiza la plantilla Word 275 conservando su formato original."""

    def __init__(self, template_path: Path, mapping: FieldMappingConfig) -> None:
        self.template_path = template_path
        self.mapping = mapping

    def inspect_template(self) -> TemplateInspectionResult:
        canonical = [f.template_var for f in self.mapping.fields]
        mapped_norm: set[str] = set()
        for f in self.mapping.fields:
            mapped_norm.add(_normalize_placeholder(f.template_var))
            for a in f.aliases:
                mapped_norm.add(_normalize_placeholder(a))

        if not self.template_path.exists():
            return TemplateInspectionResult(
                template_exists=False,
                template_path=self.template_path,
                template_variables=[],
                mapped_variables=canonical,
            )

        jinja_vars: list[str] = []
        try:
            doc = DocxTemplate(str(self.template_path))
            jinja_vars = list(doc.get_undeclared_template_variables())
        except Exception:
            jinja_vars = []
        merge_vars = self._extract_mergefield_variables(self.template_path)
        undeclared = sorted({_normalize_placeholder(v) for v in (jinja_vars + merge_vars) if v})
        auto_vars = {"fecha_generacion"}

        tpl_set = set(undeclared)
        unmapped = sorted(tpl_set - mapped_norm - auto_vars)
        unused = sorted(
            tv
            for tv in canonical
            if _normalize_placeholder(tv) not in tpl_set and not any(_normalize_placeholder(a) in tpl_set for a in self.mapping.fields_by_var().get(tv, []))
        )
        # simpler unused: canonical vars whose normalized form nor aliases appear
        unused = []
        for f in self.mapping.fields:
            keys = {_normalize_placeholder(f.template_var), *(_normalize_placeholder(a) for a in f.aliases)}
            if not (keys & tpl_set):
                unused.append(f.template_var)

        return TemplateInspectionResult(
            template_exists=True,
            template_path=self.template_path,
            template_variables=undeclared,
            mapped_variables=canonical,
        )._with_computed(unmapped, sorted(unused))

    def validate_payload(self, values: dict[str, str]) -> tuple[list[str], list[str]]:
        """Retorna (campos_requeridos_faltantes, campos_ambiguos).

        Los valores de "no aplica" (p. ej. ``N/A``) cuentan como respuesta válida:
        no se marcan como faltantes ni como ambiguos, aunque el campo sea obligatorio.
        """
        ambiguous_set = self.mapping.ambiguous_set()
        not_applicable_set = self.mapping.not_applicable_set()
        missing: list[str] = []
        ambiguous: list[str] = []

        for field in self.mapping.fields:
            val = (values.get(field.template_var) or "").strip()
            if not val:
                if field.required:
                    missing.append(field.label)
                continue
            if val.upper() in not_applicable_set:
                continue
            if field.check_ambiguous and val.upper() in ambiguous_set:
                ambiguous.append(field.label)

        return missing, ambiguous

    def render_docx(self, values: dict[str, str]) -> io.BytesIO:
        """Llena la plantilla Word 275 en memoria sin alterar estilos ni tablas."""
        if not self.template_path.exists():
            raise FileNotFoundError(
                f"No se encontró la plantilla Word 275 en: {self.template_path}"
            )

        context = self._build_context(values)

        rendered = self._render_jinja(context)
        output = self._render_mergefields(rendered, context)
        output.seek(0)
        return output

    def _build_context(self, values: dict[str, str]) -> dict[str, str]:
        not_applicable = self.mapping.not_applicable_set()
        context: dict[str, str] = {}
        for field in self.mapping.fields:
            raw_value = values.get(field.template_var)
            cleaned = "" if raw_value is None else str(raw_value).strip()
            value = cleaned or field.default
            if field.auto_today:
                value = datetime.now().strftime("%Y-%m-%d")
            value = self._format_template_value(field, value, not_applicable)
            keys = {field.template_var, *field.aliases, *(_normalize_placeholder(a) for a in field.aliases)}
            for key in keys:
                if key:
                    context[key] = value

        context.setdefault("fecha_generacion", _format_spanish_long_date(datetime.now().strftime("%Y-%m-%d")))
        return context

    @staticmethod
    def _format_template_value(field, value: str, not_applicable: set[str]) -> str:
        if not value:
            return ""
        if value.strip().upper() in not_applicable:
            return value.strip()
        fmt = (field.format or "").lower()
        if fmt == "date_long_es_comma":
            return _format_spanish_comma_date(value)
        if fmt == "date_long_es_del":
            return _format_spanish_del_date(value)
        if fmt == "date_long_es_lower":
            return _format_spanish_long_date(value).lower()
        if field.type == "date" or fmt in {"date_long_es", "date_long_es_upper"}:
            formatted = _format_spanish_long_date(value)
            if fmt == "date_long_es_upper":
                return formatted.upper()
            return formatted
        return value

    def _render_jinja(self, context: dict[str, str]) -> bytes:
        try:
            doc = DocxTemplate(str(self.template_path))
            doc.render(context)
            buf = io.BytesIO()
            doc.save(buf)
            return buf.getvalue()
        except Exception:
            return self.template_path.read_bytes()

    @staticmethod
    def _should_keep_keiler_signature(ctx: dict[str, str]) -> bool:
        """Incluye la firma gráfica de Keiler Rojas solo si él es el firmante/planificador."""
        raw_signer = ctx["firmante"] if "firmante" in ctx else ctx.get("planificador_responsable", "")
        normalized = _normalize_placeholder(raw_signer or "").replace("_", " ").strip()
        return normalized == "keiler rojas"

    @staticmethod
    def _extract_signature_rids(zin: zipfile.ZipFile) -> set[str]:
        if "word/_rels/document.xml.rels" not in zin.namelist():
            return set()
        try:
            rels = etree.fromstring(zin.read("word/_rels/document.xml.rels"))
        except Exception:
            return set()
        rids: set[str] = set()
        for rel in rels:
            target = (rel.get("Target") or "").replace("\\", "/").lower()
            if target.endswith("/image2.png") or target == "media/image2.png" or target == "image2.png":
                rid = rel.get("Id")
                if rid:
                    rids.add(rid)
        return rids

    @staticmethod
    def _strip_signature_from_rels(rels_bytes: bytes, signature_rids: set[str]) -> bytes:
        if not signature_rids:
            return rels_bytes
        try:
            rels = etree.fromstring(rels_bytes)
        except Exception:
            return rels_bytes
        removed = False
        for rel in list(rels):
            if rel.get("Id") in signature_rids:
                rels.remove(rel)
                removed = True
        if not removed:
            return rels_bytes
        return etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    @classmethod
    def _render_mergefields(cls, docx_bytes: bytes, context: dict[str, str]) -> io.BytesIO:
        normalized_ctx = {_normalize_placeholder(k): v for k, v in context.items()}
        # También indexar por clave exacta normalizada de alias ya normalizados
        for k, v in context.items():
            nk = _normalize_placeholder(k)
            if nk:
                normalized_ctx[nk] = v

        keep_signature = cls._should_keep_keiler_signature(normalized_ctx)
        inp = io.BytesIO(docx_bytes)
        out = io.BytesIO()
        with zipfile.ZipFile(inp, "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            strip_rids = set() if keep_signature else cls._extract_signature_rids(zin)
            for item in zin.infolist():
                if strip_rids and item.filename.lower() == "word/media/image2.png":
                    continue
                data = zin.read(item.filename)
                if item.filename == "word/_rels/document.xml.rels" and strip_rids:
                    data = cls._strip_signature_from_rels(data, strip_rids)
                elif item.filename.startswith("word/") and item.filename.endswith(".xml"):
                    rids_to_strip = strip_rids if item.filename == "word/document.xml" else set()
                    data = cls._replace_fields_in_xml(data, normalized_ctx, rids_to_strip)
                zout.writestr(item, data)
        out.seek(0)
        return out

    @classmethod
    def _replace_fields_in_xml(
        cls,
        xml_bytes: bytes,
        ctx: dict[str, str],
        strip_signature_rids: set[str] | None = None,
    ) -> bytes:
        try:
            root = etree.fromstring(xml_bytes)
        except Exception:
            return xml_bytes
        changed = False
        changed |= cls._replace_simple_fields(root, ctx)
        changed |= cls._replace_complex_fields(root, ctx)
        changed |= cls._replace_chevron_text(root, ctx)
        if strip_signature_rids:
            changed |= cls._strip_signature_drawings(root, strip_signature_rids)
        if not changed:
            return xml_bytes
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    @staticmethod
    def _strip_signature_drawings(root, signature_rids: set[str]) -> bool:
        changed = False
        r_embed_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
        for drawing in list(root.xpath(".//*[local-name()='drawing']")):
            blips = drawing.xpath(".//*[local-name()='blip']")
            if any(b.get(r_embed_attr) in signature_rids for b in blips):
                parent = drawing.getparent()
                if parent is not None:
                    parent.remove(drawing)
                    changed = True
        return changed

    @classmethod
    def _replace_simple_fields(cls, root, ctx: dict[str, str]) -> bool:
        changed = False
        for fld in list(root.findall(f".//{{{W_NS}}}fldSimple")):
            instr = fld.get(f"{{{W_NS}}}instr", "")
            name = cls._mergefield_name(instr)
            if not name:
                continue
            key = _normalize_placeholder(name)
            if key not in ctx:
                continue
            value = ctx[key]
            runs = fld.findall(f"{{{W_NS}}}r")
            run = etree.Element(f"{{{W_NS}}}r")
            if runs:
                rpr = runs[0].find(f"{{{W_NS}}}rPr")
                if rpr is not None:
                    run.append(etree.fromstring(etree.tostring(rpr)))
            cls._set_run_text(run, value)
            parent = fld.getparent()
            if parent is None:
                continue
            idx = list(parent).index(fld)
            parent.remove(fld)
            parent.insert(idx, run)
            changed = True
        return changed

    @classmethod
    def _replace_complex_fields(cls, root, ctx: dict[str, str]) -> bool:
        changed = False
        for p in root.findall(f".//{{{W_NS}}}p"):
            runs = list(p.findall(f"{{{W_NS}}}r"))
            i = 0
            while i < len(runs):
                r = runs[i]
                fld_char = r.find(f"{{{W_NS}}}fldChar")
                if fld_char is None or fld_char.get(f"{{{W_NS}}}fldCharType") != "begin":
                    i += 1
                    continue
                # collect field
                instr_parts = []
                separate_idx = None
                end_idx = None
                j = i
                while j < len(runs):
                    rr = runs[j]
                    it = rr.find(f"{{{W_NS}}}instrText")
                    if it is not None and it.text:
                        instr_parts.append(it.text)
                    fc = rr.find(f"{{{W_NS}}}fldChar")
                    if fc is not None:
                        t = fc.get(f"{{{W_NS}}}fldCharType")
                        if t == "separate":
                            separate_idx = j
                        elif t == "end":
                            end_idx = j
                            break
                    j += 1
                if end_idx is None:
                    i += 1
                    continue
                name = cls._mergefield_name("".join(instr_parts))
                key = _normalize_placeholder(name) if name else ""
                if key in ctx:
                    value = ctx[key]
                    target_runs = runs[separate_idx + 1 : end_idx] if separate_idx is not None else []
                    if not target_runs:
                        # no separate/result, insert in begin run? rare; set begin run text
                        target_runs = [runs[i]]
                    cls._set_run_text(target_runs[0], value)
                    for rr in target_runs[1:]:
                        cls._set_run_text(rr, "")
                    for k in range(i, end_idx + 1):
                        rr = runs[k]
                        if rr in target_runs:
                            continue
                        parent = rr.getparent()
                        if parent is not None:
                            parent.remove(rr)
                    changed = True
                i = end_idx + 1
        return changed

    @classmethod
    def _replace_chevron_text(cls, root, ctx: dict[str, str]) -> bool:
        changed = False
        for t in root.findall(f".//{{{W_NS}}}t"):
            text = t.text or ""
            if "«" not in text:
                continue

            def repl(m):
                key = _normalize_placeholder(m.group(1))
                return ctx.get(key, m.group(0))

            new_text = re.sub(r"«([^»]+)»", repl, text)
            if new_text != text:
                t.text = new_text
                if new_text != new_text.strip() or "  " in new_text:
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                changed = True
        return changed

    @staticmethod
    def _mergefield_name(instr: str) -> str | None:
        m = re.search(r"MERGEFIELD\s+(?:\"([^\"]+)\"|([^\s\\]+))", instr or "", re.I)
        if not m:
            return None
        return m.group(1) or m.group(2)

    @staticmethod
    def _set_run_text(run, value: str) -> None:
        # remove existing text nodes
        for t in list(run.findall(f"{{{W_NS}}}t")):
            run.remove(t)
        t = etree.SubElement(run, f"{{{W_NS}}}t")
        if value != value.strip() or "  " in value or "\n" in value or "\t" in value:
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = value

    @classmethod
    def _extract_mergefield_variables(cls, template_path: Path) -> list[str]:
        names: set[str] = set()
        try:
            with zipfile.ZipFile(template_path) as z:
                for name in z.namelist():
                    if not (name.startswith("word/") and name.endswith(".xml")):
                        continue
                    try:
                        root = etree.fromstring(z.read(name))
                    except Exception:
                        continue
                    for fld in root.findall(f".//{{{W_NS}}}fldSimple"):
                        n = cls._mergefield_name(fld.get(f"{{{W_NS}}}instr", ""))
                        if n:
                            names.add(_normalize_placeholder(n))
                    for it in root.findall(f".//{{{W_NS}}}instrText"):
                        n = cls._mergefield_name(it.text or "")
                        if n:
                            names.add(_normalize_placeholder(n))
                    for t in root.findall(f".//{{{W_NS}}}t"):
                        for m in re.finditer(r"«([^»]+)»", t.text or ""):
                            names.add(_normalize_placeholder(m.group(1)))
        except Exception:
            return []
        return sorted(n for n in names if n)

    @staticmethod
    def build_output_filename(pattern: str, values: dict[str, str]) -> str:
        """Genera un nombre de archivo seguro reemplazando variables del patrón."""

        class _SafeDict(dict):
            def __missing__(self, key: str) -> str:
                return "SIN_DATO"

        raw_name = pattern.format_map(_SafeDict({k: v or "SIN_DATO" for k, v in values.items()}))
        normalized = unicodedata.normalize("NFKD", raw_name).encode("ascii", "ignore").decode("ascii")
        sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", normalized).strip("_")
        if not sanitized.lower().endswith(".docx"):
            sanitized = f"{sanitized}.docx"
        return sanitized or "Formato_275.docx"
