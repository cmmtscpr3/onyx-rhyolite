"""Step 2. Decide from the headline in a URL whether an article is about unrest, and whether the grievance is economic.

The rules are word lists, so every decision can be read, challenged and changed. `label(url)` returns
(is_domestic, is_unrest, is_economic). Lists were tuned on even-numbered months only; precision is measured on
odd-numbered months (see validation/).
"""
import re
from urllib.parse import unquote, urlparse

# Indonesian news groups (registered name) besides every .id site
OUTLETS = """antaranews liputan6 kompas jpnn merdeka cnnindonesia mediaindonesia beritasatu jawapos beritajatim tempo
metrotvnews tribunnews bisnis pikiran-rakyat okezone sindonews harianjogja koran-jakarta inilah detik suara kumparan
tirto suaramerdeka solopos radartegal poskotanews tvonenews cnbcindonesia kapanlagi bola tabloidbintang waspada
riaupos gatra balipost bali-post harianterbit rmol kontan investor idntimes krjogja prokal sumutpos fajar
jurnas aktual akurat galamedianews ayobandung ayojakarta wartaekonomi vivanews sinarharapan indopos indonesiatimur
ggwp voaindonesia bbcindonesia arrahmah hidayatullah nusabali kedaulatanrakyat timesindonesia rri
harianhaluan lampost analisadaily elshinta dnaberita lensaindonesia medanbisnisdaily malang-post""".split()


def _w(*words):
    """Whole hyphen-separated words (or phrases) in a slug."""
    return r"(?:^|-)(?:" + "|".join(words) + r")(?=-|$)"


UNREST = re.compile("|".join([
    _w(r"demo", r"(?:ber|pen|me|pe|di)?demo(?:nya)?", r"demons?trasi", r"berdemons?trasi", r"demons?tran", r"pendemo",
       r"pengunjuk-?rasa", r"(?:ber)?unjuk-?rasa", r"unras", r"turun-(?:ke-)?jalan", r"geruduk", r"menggeruduk", r"digeruduk",
       r"mogok-(?:kerja|nasional|massal|makan|jualan|operasi|narik|produksi|sidang|mengajar|berjualan|melaut|beroperasi)",
       r"long-?march", r"kerusuhan", r"massa-aksi",
       r"aksi-(?:\w+-)?(?:massa|buruh|mahasiswa|damai|protes|tolak|menolak|mogok|bela|1000|kamisan|demo\w*|unjuk|tuntut|blokir|solidaritas)",
       r"gelar-aksi", r"(?:ratusan|ribuan|puluhan)-(?:\w+-){0,2}(?:protes|tolak|tuntut|blokir|blokade)",
       r"(?:warga|buruh|mahasiswa|petani|nelayan|sopir|pedagang|ojol|guru|honorer|pekerja|karyawan|massa)-(?:\w+-){0,2}"
       r"(?:protes|blokir|blokade|geruduk|demo|mogok|segel)"),
]))
CLASH = re.compile(r"(?=.*(?:bentrok|ricuh|rusuh|gas-air-mata))(?=.*(?:mahasiswa|pelajar|massa|buruh|petani|nelayan))"
                   r"(?=.*(?:polisi|brimob|aparat|satpol|dpr|dprd|istana))")
BURUH_MOGOK = re.compile(r"(?=.*mogok)(?=.*(?:buruh|sopir|ojol|pedagang|pekerja|karyawan|nelayan|guru|dokter|angkot))")

NOT_UNREST = re.compile("|".join([
    # sport, prisons, entertainment, product demos, traffic
    _w(r"suporter", r"supporter", r"bobotoh", r"bonek", r"jakmania", r"aremania", r"persib", r"persija", r"persebaya",
       r"arema", r"psm", r"psis", r"liga-\d", r"liga-champions", r"timnas", r"wasit", r"pemain", r"laga", r"gol", r"kanjuruhan",
       r"lapas", r"rutan", r"napi", r"narapidana", r"motogp", r"piala", r"konser", r"penonton", r"film", r"drakor",
       r"sinopsis", r"demo-(?:masak|memasak|produk|day|versi|game|mobil|motor|udara|terbang|aplikasi|lagu)", r"game", r"zodiak",
       r"spoiler", r"link-nonton", r"episode", r"boeing", r"hollywood", r"motor-mogok", r"mobil-mogok", r"mesin-mogok", r"aksi-bela-diri",
       r"kpop", r"smackdown", r"ufc"),
    # unrest abroad
    _w(r"hong-?kong", r"iran", r"irak", r"israel", r"venezuela", r"prancis", r"paris", r"london", r"inggris", r"amerika",
       r"as", r"trump", r"george-floyd", r"myanmar", r"thailand", r"bangkok", r"filipina", r"manila", r"malaysia", r"india",
       r"bangladesh", r"sri-lanka", r"pakistan", r"nepal", r"suriah", r"mesir", r"yaman", r"lebanon", r"rusia", r"belarus",
       r"ukraina", r"chili(?=-(?:rusuh|demo|ricuh))", r"kolombia", r"brasil", r"spanyol", r"catalonia", r"jerman", r"belanda", r"swedia",
       r"australia", r"korea", r"korsel", r"jepang", r"kazakhstan", r"sudan", r"nigeria", r"kenya", r"afrika-selatan",
       r"turki", r"yunani", r"argentina", r"peru", r"meksiko", r"kuba", r"taiwan", r"new-york", r"washington", r"minneapolis", r"los-angeles",
       r"dunia\.\w+"),
]))
# "Indonesians protest at an embassy" is domestic unrest even though it names another country
EMBASSY = re.compile(_w(r"kedubes", r"kedutaan", r"konjen", r"boikot"))

SOLIDARITY = re.compile(r"palestina|gaza|rohingya|uighur|quran")          # never an economic grievance
ECONOMIC = re.compile("|".join([
    _w(r"harga\w*", r"mahal\w*", r"bbm", r"solar", r"pertalite", r"premium", r"elpiji", r"lpg", r"gas-(?:3|melon|subsidi)", r"subsidi\w*",
       r"sembako", r"beras", r"minyak-goreng", r"kedelai", r"telur", r"cabai", r"bawang", r"gula", r"jagung", r"gabah", r"pupuk", r"daging",
       r"inflasi", r"ekonomi", r"kelangkaan", r"langka", r"rupiah",
       # work and pay
       r"buruh", r"pekerja", r"karyawan", r"upah", r"ump", r"umk", r"umr", r"umsk", r"umsp", r"gaji", r"honor", r"honorer", r"thr", r"phk", r"pesangon",
       r"tunjangan", r"outsourcing", r"lapangan-kerja", r"tenaga-kerja", r"pengangguran", r"kspi", r"kspsi", r"ksbsi", r"kasbi", r"spsi", r"fspmi", r"serikat",
       r"cipta-kerja", r"ciptaker", r"omnibus(?:-law)?", r"tka", r"may-day", r"mayday", r"hari-buruh", r"pppk", r"p3k", r"k2", r"cpns", r"insentif", r"sertifikasi",
       r"pp-78", r"said-iqbal", r"mogok-(?:kerja|nasional|produksi|jualan|berjualan|narik|melaut)",
       # drivers, farmers, traders
       r"ojol", r"ojek", r"gojek", r"grab", r"driver", r"pengemudi", r"sopir", r"supir", r"angkot", r"taksi", r"taxi", r"tarif", r"petani", r"nelayan", r"cantrang",
       r"pedagang", r"pkl", r"peternak", r"umkm",
       # taxes and charges
       r"pajak", r"ppn", r"pbb", r"iuran", r"bpjs", r"tapera", r"retribusi", r"tdl", r"tarif-listrik", r"listrik", r"ukt", r"biaya", r"kompensasi", r"ganti-rugi",
       r"bansos", r"blt", r"utang", r"nasabah"),
]))


def slug(url):
    p = urlparse(url)
    s = unquote(p.path).lower().replace("_", "-").replace(" ", "-").replace("+", "-")
    parts = [x for x in s.split("/") if x]
    best = max(parts, key=lambda x: x.count("-"), default="")
    return re.sub(r"\.(?:html?|php|aspx?)$", "", best).strip("-")


def domain(url):
    host = urlparse(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def outlet(url):
    """Registered name of an Indonesian outlet ('kompas' for megapolitan.kompas.com), or None when foreign."""
    bits = domain(url).split(".")
    for b in reversed(bits):
        if b in _OUTLETS:
            return b
    if bits[-1] == "id":
        return bits[-3] if len(bits) >= 3 and bits[-2] in ("co", "or", "go", "ac", "web", "my", "net", "sch") else bits[-2]
    return None


_OUTLETS = set(OUTLETS) | {"viva"}


def label(url):
    if outlet(url) is None:
        return False, False, False
    s = slug(url)
    if s.count("-") < 2:                                   # no readable headline
        return True, False, False
    host = domain(url)
    foreign_desk = bool(re.match(r"(?:dunia|internasional|global|mancanegara|bola|sport|sports|otomotif|bolasport|travel|tekno)\.", host)
                        or re.search(r"/(?:internasional|dunia|global|bola|sepakbola|sport|olahraga|otomotif|entertainment|showbiz|seleb|games?)/", url))
    hit = bool(UNREST.search(s) or BURUH_MOGOK.search(s) or CLASH.search(s))
    if not hit or foreign_desk or (NOT_UNREST.search(s) and not EMBASSY.search(s)):
        return True, False, False
    return True, True, bool(ECONOMIC.search(s)) and not SOLIDARITY.search(s)
