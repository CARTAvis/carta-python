"""The channel map view, which shows a grid of channels of one image. It is available as :obj:`carta.session.Session.channel_map`, and should not be created directly."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple


from .constants import FontFamily, FontStyle
from .image import Image
from .units import FREQUENCY, VELOCITY
from .util import BasePathMixin, CartaValidationFailed, none_if_null
from .validation import (
    Boolean,
    Constant,
    NoneOr,
    Number,
    PhysicalQuantity,
    all_optional,
    requires_any_argument,
    validate,
)
from .wcs_overlay import ANY_COLOR, _color, _font, _font_id

if TYPE_CHECKING:
    from ._typing import PhysicalValue
    from .constants import PaletteColor
    from .session import Session


MAX_GRID_SIZE = 10
"""The largest number of rows or columns, which is also the largest which the GUI allows."""

MIN_FONT_SIZE = 7
"""The smallest label font size in pixels which the GUI allows."""

MAX_FONT_SIZE = 96
"""The largest label font size in pixels which the GUI allows."""


class ChannelMapLabels(NamedTuple):
    """Which values the label of each channel shows."""

    channel: bool
    """Whether the label shows the channel index."""
    frequency: bool
    """Whether the label shows the spectral value of the channel in the coordinate of the image's file, such as a frequency, or a velocity if the file's spectral axis is a velocity. A coordinate set with :obj:`carta.image.Image.set_spectral_coordinate` does not change it."""
    velocity: bool
    """Whether the label shows the radio velocity. Only images whose file has a frequency axis and a rest frequency have one."""
    frequency_unit: bool
    """Whether the frequency has its unit."""
    velocity_unit: bool
    """Whether the velocity has its unit."""


class ChannelMap(BasePathMixin):
    """The channel map view of a session.

    When the channel map is enabled, the image view shows one image as a grid of channels, starting with :obj:`start_channel` in the top-left corner. The channels are consecutive, or every :obj:`channel_step`-th channel. The image is the first visible image (:obj:`image`), and the image view has a single panel while the channel map is enabled. The settings are kept when the channel map is disabled.

    The channel map and the channel of its image follow each other:

    - Moving the image to a channel which is not shown, for example with :obj:`carta.image.Image.set_channel`, moves the channel map so that it starts with that channel, also while the channel map is disabled.
    - While the channel map is enabled, :obj:`set_start_channel` also moves the image, and the images which are spectrally matched to it, to the start channel.
    - While the channel map is enabled, another change after which the image's channel is not shown, such as a smaller grid, moves the image to the first channel shown. This happens about 0.2 seconds later.

    :obj:`carta.session.Session.export_png` exports the whole grid, and waits until all the channels are drawn.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session.
    """

    def __init__(self, session: Session) -> None:
        self.session = session
        self._base_path = "channelMapStore"

    def __repr__(self):
        """A representation with the session ID."""
        return f"ChannelMap(session_id={self.session.session_id})"

    # ENABLING

    @property
    def enabled(self) -> bool:
        """Whether the channel map is shown.

        Returns
        -------
        boolean
            Whether the channel map is shown.
        """
        return self.get_value("isChannelMapEnabled")

    @validate(Boolean())
    def set_enabled(self, enabled: bool) -> None:
        """Show or hide the channel map.

        Parameters
        ----------
        enabled : {0}
            Whether to show the channel map.
        """
        self.call_action("setChannelMapEnabled", enabled)

    def enable(self) -> None:
        """Show the channel map."""
        self.set_enabled(True)

    def disable(self) -> None:
        """Hide the channel map, and show the image view as before."""
        self.set_enabled(False)

    # CHANNELS

    @property
    def image(self) -> Image | None:
        """The image whose channels the channel map shows.

        This is the first visible image. If that is a color blending, it is its base image, but the channel map view does not support color blendings, so it shows no channels and :obj:`carta.session.Session.export_png` exports no image. If the image view shows several images in panels, the channel map shows only the panel of the active image once it is enabled, so this can be another image before :obj:`enable` is called. Enable the channel map before setting :obj:`set_start_channel` in this case.

        Returns
        -------
        :obj:`carta.image.Image` or ``None``
            The image, or ``None`` if no image is open.
        """
        image_id = none_if_null(lambda: self.get_value("displayedFrame", return_path="frameInfo.fileId"))
        return None if image_id is None else Image(self.session, image_id)

    @property
    def start_channel(self) -> int:
        """The channel in the top-left corner.

        Returns
        -------
        integer
            The channel.
        """
        return self.get_value("startChannel")

    @property
    def channels(self) -> tuple[int, ...]:
        """The channels which the channel map shows, from the top-left corner along the rows.

        They start with :obj:`start_channel`, and are :obj:`channel_step` channels apart. There are fewer channels than panels if the grid reaches the end of the image.

        Returns
        -------
        tuple of integers
            The channels.
        """
        return tuple(self.get_value("channelArray"))

    @validate(
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(PhysicalQuantity(VELOCITY)),
        NoneOr(PhysicalQuantity(FREQUENCY)),
    )
    def set_start_channel(
        self,
        channel: int | None = None,
        *,
        velocity: PhysicalValue | None = None,
        frequency: PhysicalValue | None = None,
    ) -> int:
        """Set the channel in the top-left corner.

        While the channel map is enabled, this also moves :obj:`image` to the channel. Give the channel index, or a velocity or a frequency, which selects the nearest channel of :obj:`image` as :obj:`carta.image.Image.find_channel` describes.

        Parameters
        ----------
        channel : {0}
            The channel.
        velocity : {1}
            A velocity, instead of *channel*.
        frequency : {2}
            A frequency, instead of *channel*.

        Returns
        -------
        integer
            The channel.

        Raises
        ------
        CartaValidationFailed
            If not exactly one of *channel*, *velocity* and *frequency* is given, if no image is open, if the channel is not a channel of the image, or if :obj:`carta.image.Image.find_channel` cannot find a channel for the velocity or frequency.
        """
        given = [
            name
            for name, value in (("channel", channel), ("velocity", velocity), ("frequency", frequency))
            if value is not None
        ]
        if len(given) != 1:
            raise CartaValidationFailed(
                f"Give exactly one of channel, velocity and frequency, not {' and '.join(given) if given else 'none'}."
            )
        image = self.image
        if image is None:
            raise CartaValidationFailed("Cannot set the start channel of the channel map, because no image is open.")
        if channel is None:
            channel = image.find_channel(velocity=velocity, frequency=frequency)
        else:
            depth = image.depth
            if channel >= depth:
                raise CartaValidationFailed(
                    f"Channel {channel} is not a channel of the image, which has channels 0 to {depth - 1}."
                )
        channel = int(channel)
        self.call_action("setStartChannel", channel)
        return channel

    @property
    def channel_step(self) -> int:
        """The step between the channels which the channel map shows.

        It is 1 if the channels are consecutive. See :obj:`set_channel_step`.

        Returns
        -------
        integer
            The step.
        """
        return self.get_value("channelStep")

    @validate(Number(1, interval=Number.INCLUDE_MIN, step=1))
    def set_channel_step(self, step: int) -> None:
        """Set the step between the channels which the channel map shows.

        The channel map shows every *step*-th channel from :obj:`start_channel`. This is also the step of the animator, so the animator then moves through the channels or polarizations of an image *step* at a time. The step can be set while the channel map is disabled.

        Parameters
        ----------
        step : {0}
            The step. 1 shows consecutive channels.

        Raises
        ------
        CartaValidationFailed
            If the step is larger than the number of channels of :obj:`image`, or than the largest step of the animator, which is 50. With no image open, the largest step is 1.
        """
        max_step = self.get_value("maxChannelStep")
        if step > max_step:
            if self.image is None:
                raise CartaValidationFailed(
                    f"The channel step {step} is too large. No image is open, so the largest step is {max_step}."
                )
            raise CartaValidationFailed(
                f"The channel step {step} is too large. The largest step for this image is {max_step}, the smaller of "
                "its number of channels and the largest step of the animator."
            )
        self.call_action("setChannelStep", int(step))

    # GRID

    @property
    def columns(self) -> int:
        """The number of columns.

        Returns
        -------
        integer
            The number of columns.
        """
        return self.get_value("numColumns")

    @property
    def rows(self) -> int:
        """The number of rows.

        Returns
        -------
        integer
            The number of rows.
        """
        return self.get_value("numRows")

    @requires_any_argument()
    @validate(*all_optional(Number(1, MAX_GRID_SIZE, step=1), Number(1, MAX_GRID_SIZE, step=1)))
    def set_grid(self, columns: int | None = None, rows: int | None = None) -> None:
        """Set the number of columns and rows.

        Parameters
        ----------
        columns : {0}
            The number of columns.
        rows : {1}
            The number of rows.
        """
        if columns is not None:
            self.call_action("setNumColumns", columns)
        if rows is not None:
            self.call_action("setNumRows", rows)

    # LABELS

    @property
    def labels(self) -> ChannelMapLabels:
        """Which values the label of each channel shows.

        Returns
        -------
        :obj:`carta.channel_map.ChannelMapLabels`
            The values which are shown.
        """
        state = self.session.get_value(
            "channelMapStore",
            return_path=[
                "shouldShowChannelString",
                "shouldShowFrequencyString",
                "shouldShowVelocityString",
                "shouldShowFrequencyStringUnit",
                "shouldShowVelocityStringUnit",
            ],
        )
        return ChannelMapLabels(
            channel=state["shouldShowChannelString"],
            frequency=state["shouldShowFrequencyString"],
            velocity=state["shouldShowVelocityString"],
            frequency_unit=state["shouldShowFrequencyStringUnit"],
            velocity_unit=state["shouldShowVelocityStringUnit"],
        )

    @requires_any_argument()
    @validate(*all_optional(Boolean(), Boolean(), Boolean(), Boolean(), Boolean()))
    def set_labels(
        self,
        channel: bool | None = None,
        frequency: bool | None = None,
        velocity: bool | None = None,
        frequency_unit: bool | None = None,
        velocity_unit: bool | None = None,
    ) -> None:
        """Set which values the label of each channel shows.

        By default the labels are empty. A value which is not given is not changed.

        Parameters
        ----------
        channel : {0}
            Whether to show the channel index.
        frequency : {1}
            Whether to show the spectral value of the channel in the coordinate of the image's file, such as a frequency, or a velocity if the file's spectral axis is a velocity. A coordinate set with :obj:`carta.image.Image.set_spectral_coordinate` does not change it.
        velocity : {2}
            Whether to show the radio velocity. Only images whose file has a frequency axis and a rest frequency have one.
        frequency_unit : {3}
            Whether to show the unit of the frequency.
        velocity_unit : {4}
            Whether to show the unit of the velocity.
        """
        for action, value in (
            ("setShowChannelString", channel),
            ("setShowFrequencyString", frequency),
            ("setShowVelocityString", velocity),
            ("setShowFrequencyStringUnit", frequency_unit),
            ("setShowVelocityStringUnit", velocity_unit),
        ):
            if value is not None:
                self.call_action(action, value)

    @property
    def label_font(self) -> tuple[FontFamily, FontStyle]:
        """The font of the labels.

        Returns
        -------
        member of :obj:`carta.constants.FontFamily`
            The font family.
        member of :obj:`carta.constants.FontStyle`
            The font style.
        """
        return _font(self.get_value("font"))

    @requires_any_argument()
    @validate(*all_optional(Constant(FontFamily), Constant(FontStyle)))
    def set_label_font(self, font_family: FontFamily | None = None, font_style: FontStyle | None = None) -> None:
        """Set the font of the labels.

        Parameters
        ----------
        font_family : {0}
            The font family. By default it is not changed.
        font_style : {1}
            The font style. By default it is not changed.
        """
        if font_family is None or font_style is None:
            current_family, current_style = self.label_font
            font_family = current_family if font_family is None else font_family
            font_style = current_style if font_style is None else font_style
        self.call_action("setFont", _font_id(font_family, font_style))

    @property
    def label_font_size(self) -> float:
        """The font size of the labels.

        Returns
        -------
        number
            The font size, in pixels.
        """
        return self.get_value("fontSize")

    @validate(Number(MIN_FONT_SIZE, MAX_FONT_SIZE))
    def set_label_font_size(self, font_size: float) -> None:
        """Set the font size of the labels.

        Parameters
        ----------
        font_size : {0}
            The font size, in pixels.
        """
        self.call_action("setFontSize", font_size)

    @property
    def label_color(self) -> PaletteColor | str:
        """The custom color of the labels.

        It is used only if :obj:`custom_label_color` is set. Otherwise the labels are light gray, in the color of the theme.

        Returns
        -------
        a member of :obj:`carta.constants.PaletteColor`, or string
            The palette color, or another color as an HTML color specification.
        """
        return _color(self.get_value("color"))

    @property
    def custom_label_color(self) -> bool:
        """Whether the labels use :obj:`label_color`.

        Returns
        -------
        boolean
            Whether the labels use the custom color.
        """
        return self.get_value("hasCustomColor")

    @validate(ANY_COLOR)
    def set_label_color(self, color: PaletteColor | str) -> None:
        """Set the color of the labels.

        This also sets :obj:`custom_label_color`, so that the labels use the color.

        Parameters
        ----------
        color : {0}
            The color. A palette color changes with the theme.
        """
        self.call_action("setColor", color)
        self.set_custom_label_color(True)

    @validate(Boolean())
    def set_custom_label_color(self, custom: bool) -> None:
        """Set whether the labels use :obj:`label_color` instead of the color of the theme.

        Parameters
        ----------
        custom : {0}
            Whether to use the custom color.
        """
        self.call_action("setCustomColor", custom)
