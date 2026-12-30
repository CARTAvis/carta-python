"""This module provides a collection of enums corresponding to various enumerated types and other literal lists of options defined in the frontend. The members of these enums should be used in place of literal strings and numbers to represent these values; for example: ``Colormap.VIRIDIS`` rather than ``"viridis"``."""

from enum import Enum, IntEnum, StrEnum


class _RegisteredEnum:
    """Mixin implementation shared by externally defined enum registries."""

    ENUMS = {}

    def __init_subclass__(cls, *, external_name=None, **kwargs):
        """Register an enum subclass by its external name."""
        super().__init_subclass__(**kwargs)
        if not issubclass(cls, Enum):
            return
        registry = next(base for base in cls.__mro__ if "ENUMS" in base.__dict__)
        external_name = external_name or cls.__name__
        if external_name in registry.ENUMS:
            raise ValueError(f"Duplicate enum external name {external_name!r} in {registry.__name__}")
        cls.EXTERNAL_NAME = external_name
        registry.ENUMS[external_name] = cls


class FrontendEnum(_RegisteredEnum):
    """Mixin for enums defined and validated by the CARTA frontend."""

    ENUMS = {}


class ProtobufEnum(_RegisteredEnum):
    """Mixin for enums defined and validated by CARTA protobuf messages."""

    ENUMS = {}


class CartaPythonEnum(_RegisteredEnum):
    """Mixin for enums defined and used only by carta-python."""

    ENUMS = {}


class ComplexComponent(CartaPythonEnum, StrEnum):
    """Complex component."""

    AMPLITUDE = "AMPLITUDE"
    PHASE = "PHASE"
    REAL = "REAL"
    IMAG = "IMAG"


class Colormap(FrontendEnum, StrEnum, external_name="ColorMap"):
    """All available colormaps."""

    COPPER = "copper"
    PAIRED = "paired"
    GIST_HEAT = "gist_heat"
    BRG = "brg"
    COOL = "cool"
    SUMMER = "summer"
    ORRD = "OrRd"
    TAB20C = "tab20c"
    PURPLES = "purples"
    GRAY = "gray"
    TERRAIN = "terrain"
    RDPU = "RdPu"
    SET2 = "set2"
    SPRING = "spring"
    GIST_YARG = "gist_yarg"
    RDYLBU = "RdYlBu"
    REDS = "reds"
    WINTER = "winter"
    WISTIA = "Wistia"
    RAINBOW = "rainbow"
    DARK2 = "dark2"
    ORANGES = "oranges"
    BUPU = "BuPu"
    GIST_EARTH = "gist_earth"
    PUBU = "PuBu"
    PINK = "pink"
    PUOR = "PuOr"
    PASTEL2 = "pastel2"
    PIYG = "PiYG"
    GIST_NCAR = "gist_ncar"
    PURD = "PuRd"
    PLASMA = "plasma"
    GIST_STERN = "gist_stern"
    HOT = "hot"
    PUBUGN = "PuBuGn"
    YLORRD = "YlOrRd"
    ACCENT = "accent"
    MAGMA = "magma"
    SET1 = "set1"
    GNBU = "GnBu"
    GREENS = "greens"
    CMRMAP = "CMRmap"
    GIST_RAINBOW = "gist_rainbow"
    PRISM = "prism"
    HSV = "hsv"
    BLUES = "Blues"
    VIRIDIS = "viridis"
    YLGN = "YlGn"
    SPECTRAL = "spectral"
    RDBU = "RdBu"
    TAB20 = "tab20"
    GREYS = "greys"
    FLAG = "flag"
    JET = "jet"
    SEISMIC = "seismic"
    PRGN = "PRGn"
    COOLWARM = "coolwarm"
    YLORBR = "YlOrBr"
    RDYLGN = "RdYlGn"
    BONE = "bone"
    AUTUMN = "autumn"
    BRBG = "BrBG"
    GNUPLOT2 = "gnuplot2"
    RDGY = "RdGy"
    BINARY = "binary"
    GNUPLOT = "gnuplot"
    BUGN = "BuGn"
    GIST_GRAY = "gist_gray"
    NIPY_SPECTRAL = "nipy_spectral"
    SET3 = "set3"
    TAB20B = "tab20b"
    PASTEL1 = "pastel1"
    AFMHOT = "afmhot"
    CUBEHELIX = "cubehelix"
    YLGNBU = "YlGnBu"
    OCEAN = "ocean"
    OKABE_ITO = "okabe_ito"
    TAB10 = "tab10"
    BWR = "bwr"
    INFERNO = "inferno"
    BLUE = "Blue"
    CYAN = "Cyan"
    GREEN = "Green"
    MAGENTA = "Magenta"
    ORANGE = "Orange"
    RED = "Red"
    VIOLET = "Violet"
    YELLOW = "Yellow"
    BERLIN = "berlin"
    CIVIDIS = "cividis"
    MANAGUA = "managua"
    TURBO = "turbo"
    TWILIGHT = "twilight"
    TWILIGHT_SHIFTED = "twilight_shifted"
    VANIMO = "vanimo"


class ColormapSet(FrontendEnum, StrEnum):
    """Colormap sets for color blending."""

    RGB = "RGB"
    CMY = "CMY"
    RAINBOW = "Rainbow"


class ImageType(FrontendEnum, IntEnum):
    """View item types, corresponding to the frontend ImageType enum."""

    FRAME = 0
    COLOR_BLENDING = 1
    PV_PREVIEW = 2


class VersionMismatchAction(CartaPythonEnum, StrEnum):
    """Action to take when a CARTA version check does not pass."""

    WARN = "warn"
    ERROR = "error"


class Statistic(CartaPythonEnum, StrEnum):
    """Statistics of a region, by the names which the CARTA backend uses.

    :obj:`carta.image.Image.statistics` returns each of them, but those from :obj:`MEDIAN` to :obj:`MED_ABS_DEV_MED` only with ``quantiles=True``, and :obj:`MEAN_OF_COMPONENTS` only for a computed polarization. :obj:`carta.image.Image.spectral_profile` can use each of them except :obj:`NAN_COUNT`.
    """

    NUM_PIXELS = "NumPixels"
    """The number of pixels which are not NaN. The other statistics are computed from these pixels."""
    NAN_COUNT = "NanCount"
    """The number of NaN pixels."""
    SUM = "Sum"
    """The sum of the pixel values."""
    FLUX_DENSITY = "FluxDensity"
    """The flux density, which needs a beam or a unit per pixel."""
    MEAN = "Mean"
    """The mean of the pixel values."""
    RMS = "RMS"
    """The root mean square of the pixel values."""
    SIGMA = "Sigma"
    """The standard deviation of the pixel values."""
    SUM_SQ = "SumSq"
    """The sum of the squares of the pixel values."""
    MIN = "Min"
    """The smallest pixel value."""
    MAX = "Max"
    """The largest pixel value."""
    EXTREMA = "Extrema"
    """The pixel value which is furthest from zero."""
    MEDIAN = "Median"
    """The median of the pixel values."""
    Q1 = "Q1"
    """The first quartile of the pixel values."""
    Q3 = "Q3"
    """The third quartile of the pixel values."""
    QUARTILE = "Quartile"
    """The interquartile range, Q3 - Q1."""
    MED_ABS_DEV_MED = "MedAbsDevMed"
    """The median absolute deviation from the median."""
    MEAN_OF_COMPONENTS = "MeanOfComponents"
    """The computed polarization of the mean of each Stokes parameter, such as the total polarized intensity of the mean Q, U and V. :obj:`MEAN` is the mean of the computed polarization of each pixel."""


class JobStatus(CartaPythonEnum, StrEnum):
    """The status of a job which runs in the frontend, such as making moment images. See :obj:`carta.jobs.Job`."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Scaling(FrontendEnum, IntEnum, external_name="FrameScaling"):
    """Colormap scaling types."""

    LINEAR = 0
    LOG = 1
    SQRT = 2
    SQUARE = 3
    POWER = 4
    GAMMA = 5
    EXP = 6
    CUSTOM = 7
    SINH = 8
    ASINH = 9


class ClipRule(FrontendEnum, StrEnum):
    """Rules which choose the scaling type and the clip range of an image."""

    AUTO = "auto"
    """From the noise and the peak. The scaling type is ``ASINH`` if the image has bright sources, and ``LINEAR`` otherwise."""
    ZSCALE = "zscale"
    """``LINEAR``, around the median, similar to zscale of DS9. It shows faint structure best, and bright sources are saturated."""


class HipsProjection(FrontendEnum, StrEnum):
    """The projections of the images of sky surveys (HiPS), by their FITS codes."""

    AZP = "AZP"
    SZP = "SZP"
    TAN = "TAN"
    STG = "STG"
    SIN = "SIN"
    ARC = "ARC"
    ZPN = "ZPN"
    ZEA = "ZEA"
    AIR = "AIR"
    CYP = "CYP"
    CEA = "CEA"
    CAR = "CAR"
    MER = "MER"
    COP = "COP"
    COE = "COE"
    COD = "COD"
    COO = "COO"
    SFL = "SFL"
    PAR = "PAR"
    MOL = "MOL"
    AIT = "AIT"
    BON = "BON"
    PCO = "PCO"
    TSC = "TSC"
    CSC = "CSC"
    QSC = "QSC"
    HPX = "HPX"
    XPH = "XPH"


class Theme(FrontendEnum, StrEnum):
    """The themes of the CARTA window. ``AUTO`` follows the browser or the operating system."""

    AUTO = "auto"
    LIGHT = "light"
    DARK = "dark"


class CoordinateSystem(FrontendEnum, StrEnum, external_name="SystemType"):
    """Coordinate systems."""

    AUTO = "AUTO"
    ECLIPTIC = "ECLIPTIC"
    FK4 = "FK4"
    FK5 = "FK5"
    GALACTIC = "GALACTIC"
    ICRS = "ICRS"
    IMAGE = "CARTESIAN"


class NumberFormat(FrontendEnum, StrEnum, external_name="NumberFormatType"):
    """Number formats."""

    DEGREES = "d"
    HMS = "hms"
    DMS = "dms"


class SpatialAxis(CartaPythonEnum, StrEnum):
    """Spatial axes."""

    X = "x"
    Y = "y"


class LabelType(FrontendEnum, StrEnum):
    """Label types."""

    INTERIOR = "Interior"
    EXTERIOR = "Exterior"


class BeamType(FrontendEnum, StrEnum):
    """Beam types."""

    OPEN = "open"
    SOLID = "solid"


# BlueprintJS colour palettes (2 and 4), from the version which the frontend uses, made with scripts/update_palette_colours.py
LIGHT_THEME = {
    "BLACK": "#111418",
    "BLUE": "#215db0",
    "CERULEAN": "#0f6894",
    "DARK_GRAY": "#252a31",
    "FOREST": "#238c2c",
    "GOLD": "#866103",
    "GRAY": "#738091",
    "GREEN": "#1c6e42",
    "INDIGO": "#634dbf",
    "LIGHT_GRAY": "#dce0e5",
    "LIME": "#5a701a",
    "ORANGE": "#935610",
    "RED": "#ac2f33",
    "ROSE": "#c22762",
    "SEPIA": "#7a542e",
    "TURQUOISE": "#007067",
    "VERMILION": "#b83211",
    "VIOLET": "#7c327c",
    "WHITE": "#ffffff",
}

DARK_THEME = {
    "BLACK": "#111418",
    "BLUE": "#4c90f0",
    "CERULEAN": "#3fa6da",
    "DARK_GRAY": "#383e47",
    "FOREST": "#43bf4d",
    "GOLD": "#f0b726",
    "GRAY": "#abb3bf",
    "GREEN": "#32a467",
    "INDIGO": "#9881f3",
    "LIGHT_GRAY": "#edeff2",
    "LIME": "#b6d94c",
    "ORANGE": "#ec9a3c",
    "RED": "#e76a6e",
    "ROSE": "#f5498b",
    "SEPIA": "#af855a",
    "TURQUOISE": "#13c9ba",
    "VERMILION": "#eb6847",
    "VIOLET": "#bd6bbd",
    "WHITE": "#ffffff",
}


class PaletteColor(CartaPythonEnum, StrEnum):
    """Palette colours used for WCS overlay elements.

    ``COBALT`` is another name of ``CERULEAN``, kept for scripts written for older versions; the frontend has no cobalt colour.

    Members of this enum class have additional attributes.

    Attributes
    ----------
    rgb_light : string
        The RGB value of this palette colour in the light theme.
    rgb_dark : string
        The RGB value of this palette colour in the dark theme.
    """

    def __init__(self, value):
        name = value.removeprefix("auto-").upper()
        self.rgb_light = LIGHT_THEME[name]
        self.rgb_dark = DARK_THEME[name]

    BLUE = "auto-blue"
    ORANGE = "auto-orange"
    GREEN = "auto-green"
    RED = "auto-red"
    VERMILION = "auto-vermilion"
    ROSE = "auto-rose"
    VIOLET = "auto-violet"
    SEPIA = "auto-sepia"
    INDIGO = "auto-indigo"
    GRAY = "auto-gray"
    LIME = "auto-lime"
    TURQUOISE = "auto-turquoise"
    FOREST = "auto-forest"
    GOLD = "auto-gold"
    CERULEAN = "auto-cerulean"
    LIGHT_GRAY = "auto-light_gray"
    DARK_GRAY = "auto-dark_gray"
    WHITE = "auto-white"
    BLACK = "auto-black"
    # The frontend calls this colour cerulean.
    COBALT = "auto-cerulean"


class Overlay(CartaPythonEnum, StrEnum):
    """WCS overlay elements.

    Member values are paths to stores corresponding to these elements, relative to the WCS overlay store.
    """

    GLOBAL = "global"
    TITLE = "title"
    GRID = "grid"
    BORDER = "border"
    TICKS = "ticks"
    AXES = "axes"
    NUMBERS = "numbers"
    LABELS = "labels"
    COLORBAR = "colorbar"
    BEAM = "beam.settingsForDisplay"


class SmoothingMode(ProtobufEnum, IntEnum):
    """Contour smoothing modes."""

    NO_SMOOTHING = 0
    BLOCK_AVERAGE = 1
    GAUSSIAN_BLUR = 2


class VectorOverlaySource(FrontendEnum, IntEnum):
    """Vector overlay source."""

    NONE = -1
    CURRENT = 0
    COMPUTED = 1


class Auto(CartaPythonEnum, StrEnum):
    """Special value for parameters to be calculated automatically."""

    AUTO = "Auto"


class ContourDashMode(FrontendEnum, StrEnum):
    """Contour dash modes."""

    NONE = "None"
    DASHED = "Dashed"
    NEGATIVE_ONLY = "Negative only"


PROTO_POLARIZATION = {
    "I": 1,
    "Q": 2,
    "U": 3,
    "V": 4,
    "RR": 5,
    "LL": 6,
    "RL": 7,
    "LR": 8,
    "XX": 9,
    "YY": 10,
    "XY": 11,
    "YX": 12,
    "PTOTAL": 13,
    "PLINEAR": 14,
    "PFTOTAL": 15,
    "PFLINEAR": 16,
    "PANGLE": 17,
}


class Polarization(FrontendEnum, IntEnum, external_name="Polarizations"):
    """Polarizations, corresponding to the POLARIZATIONS enum in the frontend."""

    def __init__(self, value):
        self.proto_index = PROTO_POLARIZATION[self.name]

    YX = -8
    XY = -7
    YY = -6
    XX = -5
    LR = -4
    RL = -3
    LL = -2
    RR = -1
    I = 1
    Q = 2
    U = 3
    V = 4
    PTOTAL = 13
    PLINEAR = 14
    PFTOTAL = 15
    PFLINEAR = 16
    PANGLE = 17


class PanelMode(CartaPythonEnum, IntEnum):
    """Panel modes."""

    SINGLE = 0
    MULTIPLE = 1


class GridMode(FrontendEnum, StrEnum, external_name="ImagePanelMode"):
    """Grid modes."""

    DYNAMIC = "dynamic"
    FIXED = "fixed"
    NONE = "none"


class FileType(ProtobufEnum, IntEnum):
    """File types corresponding to the protobuf enum."""

    CASA = 0
    CRTF = 1
    DS9_REG = 2
    FITS = 3
    HDF5 = 4
    MIRIAD = 5
    UNKNOWN = 6
    ZARR = 7
    ASDF = 8


class RegionType(ProtobufEnum, IntEnum):
    """Region types corresponding to the protobuf enum."""

    def __init__(self, value):
        self.is_annotation = self.name.startswith("ANN") and self.name != "ANNULUS"
        self.label = f"{self.name[3:].title()} - Ann" if self.is_annotation else self.name.title()

    POINT = 0
    LINE = 1
    POLYLINE = 2
    RECTANGLE = 3
    ELLIPSE = 4
    ANNULUS = 5
    POLYGON = 6
    ANNPOINT = 7
    ANNLINE = 8
    ANNPOLYLINE = 9
    ANNRECTANGLE = 10
    ANNELLIPSE = 11
    ANNPOLYGON = 12
    ANNVECTOR = 13
    ANNRULER = 14
    ANNTEXT = 15
    ANNCOMPASS = 16
    ANNANNULUS = 17


class CoordinateType(ProtobufEnum, IntEnum):
    """Coordinate types corresponding to the protobuf enum."""

    PIXEL = 0
    WORLD = 1


class PointShape(ProtobufEnum, IntEnum, external_name="PointAnnotationShape"):
    """Point annotation shapes corresponding to the protobuf enum."""

    SQUARE = 0
    BOX = 1
    CIRCLE = 2
    CIRCLE_LINED = 3
    DIAMOND = 4
    DIAMOND_LINED = 5
    CROSS = 6
    X = 7
    CROSSHAIR = 8
    """A cross which is open in the middle, so that it does not cover the source."""
    CROSSHAIR_UPPER_RIGHT = 9
    """The upper and the right line of a crosshair."""
    CROSSHAIR_UPPER_LEFT = 10
    """The upper and the left line of a crosshair."""
    CROSSHAIR_LOWER_LEFT = 11
    """The lower and the left line of a crosshair."""
    CROSSHAIR_LOWER_RIGHT = 12
    """The lower and the right line of a crosshair."""


class TextPosition(ProtobufEnum, IntEnum, external_name="TextAnnotationPosition"):
    """Text annotation positions corresponding to the protobuf enum."""

    CENTER = 0
    UPPER_LEFT = 1
    UPPER_RIGHT = 2
    LOWER_LEFT = 3
    LOWER_RIGHT = 4
    TOP = 5
    BOTTOM = 6
    LEFT = 7
    RIGHT = 8


class AnnotationFontStyle(FrontendEnum, StrEnum, external_name="FontStyle"):
    """Font styles which may be used in annotations."""

    NORMAL = "Normal"
    BOLD = "Bold"
    ITALIC = "Italic"
    BOLD_ITALIC = "Italic Bold"


class AnnotationFont(FrontendEnum, StrEnum, external_name="Font"):
    """Fonts which may be used in annotations."""

    HELVETICA = "Helvetica"
    TIMES = "Times"
    COURIER = "Courier"


class FontFamily(CartaPythonEnum, IntEnum):
    """Font family used in WCS overlay components."""

    SANS_SERIF = 0
    TIMES = 1
    ARIAL = 2
    PALATINO = 3
    COURIER_NEW = 4


class FontStyle(CartaPythonEnum, IntEnum):
    """Font style used in WCS overlay components."""

    NORMAL = 0
    ITALIC = 1
    BOLD = 2
    BOLD_ITALIC = 3


class ColorbarPosition(CartaPythonEnum, StrEnum):
    """Colorbar positions."""

    RIGHT = "right"
    TOP = "top"
    BOTTOM = "bottom"


class SpectralSystem(FrontendEnum, StrEnum):
    """Spectral systems."""

    LSRK = "LSRK"
    LSRD = "LSRD"
    BARY = "BARYCENT"
    TOPO = "TOPOCENT"


class SpectralUnit(FrontendEnum, StrEnum):
    """Spectral units. :obj:`carta.constants.FrequencyUnit` has only the frequency units."""

    KMS = "km/s"
    MS = "m/s"
    GHZ = "GHz"
    MHZ = "MHz"
    KHZ = "kHz"
    HZ = "Hz"
    M = "m"
    MM = "mm"
    UM = "um"
    NM = "nm"
    ANGSTROM = "Angstrom"
    M_SQUARE = "m^2"
    MM_SQUARE = "mm^2"
    UM_SQUARE = "um^2"
    NM_SQUARE = "nm^2"
    ANGSTROM_SQUARE = "Angstrom^2"


SPECTRAL_TYPE_DESCRIPTION = {
    "CHANNEL": "Channel",
    "NATIVE": "Native",
    "VRAD": "Radio velocity",
    "VOPT": "Optical velocity",
    "FREQ": "Frequency",
    "WAVE": "Vacuum wavelength",
    "AWAV": "Air wavelength",
}


SPECTRAL_TYPE_UNITS = {
    "CHANNEL": tuple(),
    "NATIVE": tuple(),
    "VRAD": (SpectralUnit.KMS, SpectralUnit.MS),
    "VOPT": (SpectralUnit.KMS, SpectralUnit.MS),
    "FREQ": (SpectralUnit.GHZ, SpectralUnit.MHZ, SpectralUnit.KHZ, SpectralUnit.HZ),
    "WAVE": (SpectralUnit.MM, SpectralUnit.M, SpectralUnit.UM, SpectralUnit.NM, SpectralUnit.ANGSTROM),
    "AWAV": (SpectralUnit.MM, SpectralUnit.M, SpectralUnit.UM, SpectralUnit.NM, SpectralUnit.ANGSTROM),
}


class SpectralType(FrontendEnum, StrEnum):
    """Spectral types.

    Members of this enum class have additional attributes.

    Attributes
    ----------
    description : string
        The human-readable description of this type.
    units : set of :obj:`carta.constants.SpectralUnit`
        The units supported for this type.
    default_unit : :obj:`carta.constants.SpectralUnit` or None
        The default unit for this type.
    """

    def __init__(self, value):
        units = SPECTRAL_TYPE_UNITS[self.name]
        self.description = SPECTRAL_TYPE_DESCRIPTION[self.name]
        self.units = set(units)
        self.default_unit = units[0] if units else None

    CHANNEL = ("CHANNEL",)
    NATIVE = ("NATIVE",)
    VRAD = ("VRAD",)
    VOPT = ("VOPT",)
    FREQ = ("FREQ",)
    WAVE = ("WAVE",)
    AWAV = ("AWAV",)


class FrequencyUnit(FrontendEnum, StrEnum):
    """Frequency units, such as the unit of a rest frequency.

    These are the frequency units of :obj:`carta.constants.SpectralUnit`, without the other spectral units.
    """

    GHZ = "GHz"
    MHZ = "MHz"
    KHZ = "kHz"
    HZ = "Hz"


MOMENT_DESCRIPTION = {
    "MEAN": ("-1", "Mean value of the spectrum"),
    "INTEGRATED": ("0", "Integrated value of the spectrum"),
    "WEIGHTED_COORD": ("1", "Intensity weighted coordinate"),
    "WEIGHTED_DISPERSION_COORD": ("2", "Intensity weighted dispersion of the coordinate"),
    "MEDIAN": ("3", "Median value of the spectrum"),
    "MEDIAN_COORD": ("4", "Median coordinate"),
    "STD_DEV": ("5", "Standard deviation about the mean of the spectrum"),
    "RMS": ("6", "Root mean square of the spectrum"),
    "ABS_MEAN_DEV": ("7", "Absolute mean deviation of the spectrum"),
    "MAX": ("8", "Maximum value of the spectrum"),
    "MAX_COORD": ("9", "Coordinate of the maximum value of the spectrum"),
    "MIN": ("10", "Minimum value of the spectrum"),
    "MIN_COORD": ("11", "Coordinate of the minimum value of the spectrum"),
}


class Moment(CartaPythonEnum, IntEnum):
    """Moments of a spectral cube, with values corresponding to the protobuf enum.

    Members of this enum class have additional attributes.

    Attributes
    ----------
    tag : string
        The tag that the GUI shows for this moment, from ``"-1"`` to ``"11"``.
    description : string
        The human-readable description of this moment.
    """

    def __init__(self, value):
        self.tag, self.description = MOMENT_DESCRIPTION[self.name]

    MEAN = 0
    INTEGRATED = 1
    WEIGHTED_COORD = 2
    WEIGHTED_DISPERSION_COORD = 3
    MEDIAN = 4
    MEDIAN_COORD = 5
    STD_DEV = 6
    RMS = 7
    ABS_MEAN_DEV = 8
    MAX = 9
    MAX_COORD = 10
    MIN = 11
    MIN_COORD = 12


class MomentMask(ProtobufEnum, IntEnum):
    """How the pixel range masks the cube when moments are made, corresponding to the protobuf enum."""

    NONE = 0
    INCLUDE = 1
    EXCLUDE = 2
