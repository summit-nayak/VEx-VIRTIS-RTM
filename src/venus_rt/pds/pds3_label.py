"""Lightweight pure-Python PDS3 / ODL label parser."""

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, BinaryIO, TextIO, Union


@dataclass
class PDS3Object:
    """Represents a PDS3 OBJECT or GROUP block."""

    name: str
    attributes: dict[str, Any] = field(default_factory=dict)
    subobjects: list["PDS3Object"] = field(default_factory=list)

    def get(self, key: str, default: Any = None) -> Any:
        return self.attributes.get(key.upper(), default)

    def __getitem__(self, key: str) -> Any:
        return self.attributes[key.upper()]

    def __contains__(self, key: str) -> bool:
        return key.upper() in self.attributes

    def find_object(self, name: str) -> Union["PDS3Object", None]:
        target = name.upper()
        for obj in self.subobjects:
            if obj.name.upper() == target:
                return obj
        return None

    def find_all_objects(self, name: str) -> list["PDS3Object"]:
        target = name.upper()
        return [obj for obj in self.subobjects if obj.name.upper() == target]


@dataclass
class PDS3Label:
    """Root container for a parsed PDS3 label file."""

    attributes: dict[str, Any] = field(default_factory=dict)
    objects: list[PDS3Object] = field(default_factory=list)

    def get(self, key: str, default: Any = None) -> Any:
        return self.attributes.get(key.upper(), default)

    def __getitem__(self, key: str) -> Any:
        return self.attributes[key.upper()]

    def __contains__(self, key: str) -> bool:
        return key.upper() in self.attributes

    def get_pointer(self, pointer_name: str) -> Union[int, tuple[str, int], None]:
        """Resolve a pointer like ^QUBE, ^IMAGE, or ^TABLE.

        Can be an integer (record number or byte offset), or a tuple
        ("filename", offset).
        """
        key = pointer_name.upper()
        if not key.startswith("^"):
            key = "^" + key
        val = self.attributes.get(key)
        if val is None:
            return None
        if isinstance(val, int):
            return val
        if isinstance(val, (list, tuple)):
            if len(val) == 2:
                return (str(val[0]), int(val[1]))
            if len(val) == 1 and isinstance(val[0], int):
                return val[0]
        try:
            return int(val)
        except (ValueError, TypeError):
            return val

    def find_object(self, name: str) -> Union[PDS3Object, None]:
        target = name.upper()
        for obj in self.objects:
            if obj.name.upper() == target:
                return obj
        return None

    def find_all_objects(self, name: str) -> list[PDS3Object]:
        target = name.upper()
        return [obj for obj in self.objects if obj.name.upper() == target]

    @property
    def record_bytes(self) -> int:
        return int(self.get("RECORD_BYTES", 512))

    @property
    def label_records(self) -> int | None:
        val = self.get("LABEL_RECORDS")
        return int(val) if val is not None else None


def _clean_pds_text(text: str) -> str:
    """Remove C-style comments and carriage returns while preserving newlines."""
    # Replace comments /* ... */
    pattern = re.compile(r"/\*.*?\*/", re.DOTALL)
    cleaned = pattern.sub(" ", text)
    return cleaned.replace("\r", "")


def _parse_scalar(val_str: str) -> Any:
    """Parse a single PDS scalar token into int, float, or string."""
    s = val_str.strip()
    if not s:
        return ""
    # Strip unit if present e.g. "60005.6 <KM>"
    unit_match = re.match(r"^(.*?)\s*<.*?>$", s)
    if unit_match:
        s = unit_match.group(1).strip()

    # Quoted string
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]

    # Integer
    try:
        return int(s)
    except ValueError:
        pass

    # Float
    try:
        return float(s)
    except ValueError:
        pass

    # Boolean / special values
    upper = s.upper()
    if upper in ("TRUE", "YES"):
        return True
    if upper in ("FALSE", "NO"):
        return False
    if upper in ("NULL", "N/A", "UNK"):
        return upper

    return s


def _parse_value(val_str: str) -> Any:
    """Parse a raw value string which could be scalar, tuple, or set."""
    s = val_str.strip()
    if not s:
        return ""

    # Sequence enclosed in (...) or {...}
    if (s.startswith("(") and s.endswith(")")) or (s.startswith("{") and s.endswith("}")):
        inner = s[1:-1].strip()
        if not inner:
            return []
        # Split by comma respecting quotes
        items = []
        current = []
        in_quote = False
        quote_char = ""
        for char in inner:
            if in_quote:
                current.append(char)
                if char == quote_char:
                    in_quote = False
            else:
                if char in ('"', "'"):
                    in_quote = True
                    quote_char = char
                    current.append(char)
                elif char == ",":
                    items.append("".join(current))
                    current = []
                else:
                    current.append(char)
        if current:
            items.append("".join(current))
        return [_parse_scalar(item) for item in items]

    return _parse_scalar(s)


def parse_pds3_label(source: Union[str, Path, BinaryIO, TextIO]) -> PDS3Label:
    """Parse a PDS3 label from string, path, or stream."""
    if isinstance(source, Path):
        with open(source, "rb") as f:
            raw_bytes = f.read(131072)
        raw_text = raw_bytes.decode("latin-1", errors="replace")
    elif isinstance(source, str):
        if "\n" not in source and len(source) < 1024 and Path(source).is_file():
            with open(source, "rb") as f:
                raw_bytes = f.read(131072)
            raw_text = raw_bytes.decode("latin-1", errors="replace")
        else:
            raw_text = source
    elif hasattr(source, "read"):
        content = source.read()
        if isinstance(content, bytes):
            raw_text = content.decode("latin-1", errors="replace")
        else:
            raw_text = str(content)
    else:
        raise TypeError(f"Unsupported source type: {type(source)}")

    cleaned = _clean_pds_text(raw_text)

    # Tokenize statements split by KEY = VALUE
    # Accumulate key-value pairs
    lines = cleaned.split("\n")
    statements: list[tuple[str, str]] = []
    current_key = ""
    current_val_lines = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        # Check for END
        if stripped == "END" or stripped.startswith("END /*"):
            break

        # Check if line starts with a key assignment
        # A key is alphanumeric with underscores, colons, or leading ^
        match = re.match(r"^(\^?[A-Za-z0-9_:]+)\s*=\s*(.*)$", stripped)
        if match:
            if current_key:
                statements.append((current_key, " ".join(current_val_lines)))
            current_key = match.group(1).upper()
            current_val_lines = [match.group(2)]
        else:
            if current_key:
                current_val_lines.append(stripped)

    if current_key:
        statements.append((current_key, " ".join(current_val_lines)))

    # Now assemble into objects / groups hierarchy
    root_attrs: dict[str, Any] = {}
    root_objects: list[PDS3Object] = []

    # Stack of (container_dict, container_objects_list, object_name)
    stack: list[PDS3Object] = []

    for key, val_str in statements:
        if key == "OBJECT" or key == "GROUP":
            obj_name = str(_parse_scalar(val_str)).upper()
            new_obj = PDS3Object(name=obj_name)
            if stack:
                stack[-1].subobjects.append(new_obj)
            else:
                root_objects.append(new_obj)
            stack.append(new_obj)
        elif key == "END_OBJECT" or key == "END_GROUP":
            if stack:
                stack.pop()
        else:
            parsed_val = _parse_value(val_str)
            if stack:
                stack[-1].attributes[key] = parsed_val
            else:
                root_attrs[key] = parsed_val

    return PDS3Label(attributes=root_attrs, objects=root_objects)


def read_pds3_label_from_file(file_path: Union[str, Path]) -> tuple[PDS3Label, int]:
    """Read and parse the PDS3 label from an attached or detached file.

    Returns:
        (label, label_byte_length): Parsed PDS3Label and the total byte size
        of the label header (to calculate offsets for attached binary data).
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDS3 file not found: {path}")

    # Read up to 256KB to capture entire label header
    with open(path, "rb") as f:
        header_bytes = f.read(262144)

    # Locate 'END' line
    # Look for b"\nEND\r\n" or b"\nEND\n" or b"\nEND "
    end_match = re.search(rb"\nEND(?:\s*[\r\n]|\s*/\*)", header_bytes)
    label_text_len = end_match.end() if end_match else len(header_bytes)

    label_str = header_bytes[:label_text_len].decode("latin-1", errors="replace")
    label = parse_pds3_label(label_str)

    # Compute total label byte length:
    # If RECORD_BYTES and LABEL_RECORDS are present, use fixed length
    record_bytes = label.record_bytes
    label_records = label.label_records
    if label_records is not None:
        label_byte_length = label_records * record_bytes
    else:
        label_byte_length = label_text_len

    return label, label_byte_length
