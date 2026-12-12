"""Décodeur des blobs de la table `properties` de game.db (Conan Exiles, UE5).

Chaque blob commence par un en-tête de 12 octets :
    int32 version du paquet (0x20c = 524), int32 version licencié (0x3fa = 1018),
    int32 « kind » (0 = valeur brute, 1 = valeur précédée d'un bloc d'en-tête propre).

Les valeurs structurées (ex. m_ProgressionInfo, CharacterLayout) sont des listes
de propriétés « taggées » au format UE 5.4+ : chaque balise porte son nom, puis
son type complet sous forme d'arbre (FPropertyTypeName : nom + nombre d'enfants,
en pré-ordre), puis sa taille et un octet de drapeaux. La liste se termine par
le nom "None".

Le décodeur est volontairement procédural et tolérant : tout type inconnu est
sauté grâce à la taille déclarée, et rendu sous forme hexadécimale.
"""

import struct

FLAG_HAS_ARRAY_INDEX = 0x01
FLAG_HAS_GUID = 0x02
FLAG_HAS_EXTENSIONS = 0x04
FLAG_BINARY_OR_NATIVE = 0x08
FLAG_BOOL_TRUE = 0x10

HEADER_SIZE = 12

# Structures sérialisées en binaire natif (UE5 : doubles pour les vecteurs).
NATIVE_STRUCTS = {
    "Vector": "<3d", "Vector2D": "<2d", "Vector4": "<4d",
    "Rotator": "<3d", "Quat": "<4d",
    "LinearColor": "<4f", "Color": "<4B", "IntPoint": "<2i",
}


class Reader:
    def __init__(self, data, pos=0):
        self.d = data
        self.p = pos

    def remaining(self):
        return len(self.d) - self.p

    def take(self, n):
        if n < 0 or self.p + n > len(self.d):
            raise ValueError(f"lecture hors limites ({n} octets à {self.p}/{len(self.d)})")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def unpack(self, fmt):
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.take(size))

    def i8(self):
        return self.unpack("<b")[0]

    def u8(self):
        return self.unpack("<B")[0]

    def i32(self):
        return self.unpack("<i")[0]

    def u32(self):
        return self.unpack("<I")[0]

    def i64(self):
        return self.unpack("<q")[0]

    def f32(self):
        return self.unpack("<f")[0]

    def f64(self):
        return self.unpack("<d")[0]

    def fstring(self):
        """FString UE : longueur int32 (négative = UTF-16), zéro terminal inclus."""
        n = self.i32()
        if n == 0:
            return ""
        if n > 0:
            raw = self.take(n)
            return raw[:-1].decode("utf-8", errors="replace")
        raw = self.take(-n * 2)
        return raw[:-2].decode("utf-16-le", errors="replace")

    def guid(self):
        return self.take(16).hex()


# --------------------------------------------------------------------------
# Type complet d'une propriété (FPropertyTypeName)
# --------------------------------------------------------------------------

def read_type_name(r):
    """Renvoie un tuple (nom, [enfants])."""
    name = r.fstring()
    count = r.i32()
    children = [read_type_name(r) for _ in range(count)]
    return (name, children)


def type_to_str(t):
    name, children = t
    if not children:
        return name
    return f"{name}<{', '.join(type_to_str(c) for c in children)}>"


# --------------------------------------------------------------------------
# Valeurs
# --------------------------------------------------------------------------

def read_text(r):
    """FText simplifié : on récupère la chaîne source quand elle est présente."""
    flags = r.u32()
    history = r.i8()
    if history == -1:  # None : chaîne invariante éventuelle
        has_invariant = r.u32()
        return r.fstring() if has_invariant else ""
    if history == 0:  # Base : namespace, clé, chaîne source
        r.fstring()
        r.fstring()
        return r.fstring()
    raise ValueError(f"historique FText non géré : {history} (flags {flags})")


def read_value(r, t, size, in_container=False):
    """Lit une valeur de type t. `size` n'est fiable qu'hors conteneur."""
    name, children = t
    if name == "IntProperty":
        return r.i32()
    if name == "UInt32Property":
        return r.u32()
    if name == "Int64Property":
        return r.i64()
    if name == "UInt64Property":
        return r.unpack("<Q")[0]
    if name == "Int16Property":
        return r.unpack("<h")[0]
    if name == "FloatProperty":
        return r.f32()
    if name == "DoubleProperty":
        return r.f64()
    if name == "BoolProperty":
        return bool(r.u8())
    if name in ("StrProperty", "NameProperty", "SoftObjectProperty",
                "ObjectProperty", "ClassProperty", "SoftClassProperty"):
        return r.fstring()
    if name == "EnumProperty":
        return r.fstring()
    if name == "ByteProperty":
        # Avec une énumération associée, la valeur est un nom ; sinon un octet.
        if children and not in_container:
            return r.fstring()
        if children and in_container:
            return r.fstring()
        return r.u8()
    if name == "TextProperty":
        return read_text(r)
    if name == "StructProperty":
        sname = children[0][0] if children else ""
        if sname == "Guid":
            return r.guid()
        if sname in NATIVE_STRUCTS:
            return list(r.unpack(NATIVE_STRUCTS[sname]))
        return read_tagged(r)
    if name in ("ArrayProperty", "SetProperty"):
        inner = children[0]
        if name == "SetProperty":
            removed = r.i32()
            for _ in range(removed):
                read_value(r, inner, 0, True)
        count = r.i32()
        return [read_value(r, inner, 0, True) for _ in range(count)]
    if name == "MapProperty":
        ktype, vtype = children[0], children[1]
        removed = r.i32()
        for _ in range(removed):
            read_value(r, ktype, 0, True)
        count = r.i32()
        out = {}
        for _ in range(count):
            k = read_value(r, ktype, 0, True)
            v = read_value(r, vtype, 0, True)
            out[k if not isinstance(k, (list, dict)) else repr(k)] = v
        return out
    if in_container:
        raise ValueError(f"type inconnu dans un conteneur : {type_to_str(t)}")
    return {"_type": type_to_str(t), "_hex": r.take(size).hex()}


def read_tagged(r):
    """Liste de propriétés taggées jusqu'à "None" (format choisi selon l'en-tête)."""
    if getattr(r, "legacy", False):
        return read_tagged_ue4(r)
    out = {}
    while r.remaining() > 0:
        name = r.fstring()
        if name == "None" or name == "":
            break
        t = read_type_name(r)
        size = r.i32()
        flags = r.u8()
        idx = 0
        if flags & FLAG_HAS_ARRAY_INDEX:
            idx = r.i32()
        if flags & FLAG_HAS_GUID:
            r.guid()
        if flags & FLAG_HAS_EXTENSIONS:
            ext = r.u8()
            if ext & 0x02:  # OverridableInformation
                r.u8()
        if t[0] == "BoolProperty":
            value = bool(flags & FLAG_BOOL_TRUE)
        else:
            start = r.p
            try:
                value = read_value(r, t, size)
            except (ValueError, struct.error) as e:
                r.p = start
                value = {"_type": type_to_str(t), "_error": str(e),
                         "_hex": r.take(size).hex()}
            if r.p != start + size:  # resynchronisation sur la taille déclarée
                r.p = start + size
        key = name if idx == 0 else f"{name}[{idx}]"
        out[key] = value
    return out


# --------------------------------------------------------------------------
# Ancien format UE4 (blobs non réécrits depuis la migration du jeu vers UE5)
# --------------------------------------------------------------------------

def read_tag_ue4(r):
    """Balise UE4 : nom, type, taille, index, données propres au type, GUID optionnel.

    Renvoie (nom, arbre de type au format UE5, taille, index, valeur bool).
    """
    name = r.fstring()
    if name in ("None", ""):
        return None
    tname = r.fstring()
    size = r.i32()
    idx = r.i32()
    t, boolval = (tname, []), None
    if tname == "StructProperty":
        sname = r.fstring()
        r.guid()
        t = (tname, [(sname, [])])
    elif tname == "BoolProperty":
        boolval = bool(r.u8())
    elif tname in ("ByteProperty", "EnumProperty"):
        enum = r.fstring()
        t = (tname, [] if enum == "None" else [(enum, [])])
    elif tname in ("ArrayProperty", "SetProperty"):
        t = (tname, [(r.fstring(), [])])
    elif tname == "MapProperty":
        t = (tname, [(r.fstring(), []), (r.fstring(), [])])
    if r.u8():
        r.guid()
    return name, t, size, idx, boolval


def read_value_ue4(r, t, size):
    name, children = t
    if name in ("ArrayProperty", "SetProperty") and children[0][0] == "StructProperty":
        if name == "SetProperty":
            r.i32()
        count = r.i32()
        inner = read_tag_ue4(r)  # balise descriptive de l'élément
        sname = inner[1][1][0][0] if inner and inner[1][1] else ""
        items = []
        for _ in range(count):
            if sname in NATIVE_STRUCTS:
                items.append(list(r.unpack(NATIVE_STRUCTS[sname])))
            elif sname == "Guid":
                items.append(r.guid())
            else:
                items.append(read_tagged_ue4(r))
        return items
    if name == "StructProperty":
        sname = children[0][0] if children else ""
        if sname == "Guid":
            return r.guid()
        if sname in NATIVE_STRUCTS:
            fmt = NATIVE_STRUCTS[sname].replace("d", "f")  # UE4 : flottants simples
            return list(r.unpack(fmt))
        return read_tagged_ue4(r)
    if name in ("ArrayProperty", "SetProperty", "MapProperty"):
        # Conteneurs de types simples : même encodage qu'en UE5.
        return read_value(r, t, size)
    return read_value(r, t, size)


def read_tagged_ue4(r):
    out = {}
    while r.remaining() > 0:
        tag = read_tag_ue4(r)
        if tag is None:
            break
        name, t, size, idx, boolval = tag
        if t[0] == "BoolProperty":
            value = boolval
        else:
            start = r.p
            try:
                value = read_value_ue4(r, t, size)
            except (ValueError, struct.error) as e:
                r.p = start
                value = {"_type": type_to_str(t), "_error": str(e), "_hex": r.take(size).hex()}
            r.p = start + size
        out[name if idx == 0 else f"{name}[{idx}]"] = value
    return out


# --------------------------------------------------------------------------
# Points d'entrée
# --------------------------------------------------------------------------

def blob_reader(blob):
    """Reader positionné après l'en-tête de 12 octets ; renvoie (reader, kind)."""
    r = Reader(blob)
    version = r.i32()
    r.i32()
    kind = r.i32()
    r.legacy = version < 0x20C  # 0x1ff observé pour les blobs UE4
    return r, kind


def decode_tagged_blob(blob):
    r, _ = blob_reader(blob)
    return read_tagged(r)


def decode_string(blob):
    r, _ = blob_reader(blob)
    return r.fstring()


def decode_int(blob):
    r, _ = blob_reader(blob)
    return r.i32()


def decode_float(blob):
    r, _ = blob_reader(blob)
    return r.f32()


def decode_vector(blob):
    r, _ = blob_reader(blob)
    return list(r.unpack("<3d"))


def decode_text(blob):
    """ThrallName / PetName : kind 1, GUID 16 octets, taille int32, puis FText."""
    r, kind = blob_reader(blob)
    if kind == 1:
        r.take(16)
        r.i32()
    return read_text(r)


def decode_owner(blob):
    """OwnerUniqueID : kind 1, bloc magique 16 octets, type int32, identifiant int64.

    Le type 3 correspond à un clan (guilde), sinon à un personnage (observé).
    """
    r, kind = blob_reader(blob)
    if kind == 1:
        r.take(16)
    owner_type = r.i32()
    owner_id = r.i64()
    return owner_type, owner_id


def decode_string_array(blob):
    """m_OwnedPerks : int32 (0), int32 nombre, puis des FString."""
    r, _ = blob_reader(blob)
    r.i32()
    n = r.i32()
    return [r.fstring() for _ in range(n)]
