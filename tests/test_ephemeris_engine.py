"""Test ephemeris engines."""

import datetime as dt
import warnings

import pytest
import pytz

from stellium.core.models import (
    CelestialPosition,
    ChartDateTime,
    ChartLocation,
    ObjectType,
)
from stellium.engines.ephemeris import (
    MissingEphemerisWarning,
    MockEphemerisEngine,
    SwissEphemerisEngine,
)


def test_missing_ephemeris_emits_capturable_warning():
    """A missing ephemeris file must warn via the warnings module.

    Previously this was a bare print to stderr -- not capturable or
    suppressible. It now emits a MissingEphemerisWarning that callers can
    catch, filter, or silence, and it dedups per object per session.
    """
    engine = SwissEphemerisEngine()
    SwissEphemerisEngine._warned_missing_ephemeris.discard("Eris")

    err = "SwissEph file 'se136199.se1' not found in PATH '/x'"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", MissingEphemerisWarning)
        engine._warn_missing_ephemeris("Eris", 10000 + 136199, err)
        # Second identical call is deduped (once per object per session).
        engine._warn_missing_ephemeris("Eris", 10000 + 136199, err)

    warns = [w for w in caught if issubclass(w.category, MissingEphemerisWarning)]
    assert len(warns) == 1
    assert "Eris" in str(warns[0].message)
    assert "download-asteroid" in str(warns[0].message)


def test_missing_ephemeris_warning_can_be_silenced():
    """MissingEphemerisWarning must be suppressible via a filter."""
    engine = SwissEphemerisEngine()
    SwissEphemerisEngine._warned_missing_ephemeris.discard("Chiron")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("ignore", MissingEphemerisWarning)
        engine._warn_missing_ephemeris(
            "Chiron", 15, "SwissEph file 'seas_12.se1' not found in PATH '/x'"
        )

    assert not caught


def test_mock_ephemeris_engine():
    """Test the mock ephemeris engine."""
    engine = MockEphemerisEngine()

    datetime = ChartDateTime(
        utc_datetime=dt.datetime(2000, 1, 1, 12, 0, tzinfo=pytz.UTC),
        julian_day=2451545.0,
    )
    location = ChartLocation(latitude=0, longitude=0)

    positions = engine.calculate_positions(datetime, location, objects=["Sun", "Moon"])

    assert len(positions) == 2
    sun = next(p for p in positions if p.name == "Sun")
    assert sun.longitude == 0.0
    assert sun.sign == "Aries"


def test_swiss_ephemeris_engine():
    """Test Swiss Ephemeris calculation."""
    engine = SwissEphemerisEngine()

    # Einstein's birth date
    datetime = ChartDateTime(
        utc_datetime=dt.datetime(
            1879, 3, 14, 11, 30, tzinfo=pytz.timezone("Europe/Berlin")
        ),
        julian_day=2407422.9791667,
    )
    location = ChartLocation(latitude=48.3984, longitude=9.9916, name="Ulm, Germany")

    positions = engine.calculate_positions(datetime, location, objects=["Sun", "Moon"])

    assert len(positions) == 2

    sun = next(p for p in positions if p.name == "Sun")
    assert sun.sign == "Pisces"  # Sun in Pisces for mid-March
    assert not sun.is_retrograde

    moon = next(p for p in positions if p.name == "Moon")
    assert moon.name == "Moon"
    assert 0 <= moon.longitude < 360


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_missing_true_node_raises_value_error_instead_of_stop_iteration(monkeypatch):
    """A skipped True Node must not leak a bare StopIteration.

    When the True Node position is unavailable (for example a missing
    ephemeris file), calculate_positions used to call next() on an empty
    generator and raise StopIteration.
    """
    engine = SwissEphemerisEngine()
    chart_datetime = ChartDateTime(
        utc_datetime=dt.datetime(2000, 1, 1, 12, 0, tzinfo=pytz.UTC),
        julian_day=2451545.0,
    )
    location = ChartLocation(latitude=0, longitude=0)

    def fake_calculate_single_position(julian_day, object_id, object_name, config):
        if object_name == "True Node":
            return None
        return CelestialPosition(
            name=object_name,
            object_type=ObjectType.PLANET,
            longitude=0.0,
        )

    monkeypatch.setattr(
        engine, "_calculate_single_position", fake_calculate_single_position
    )

    with pytest.raises(ValueError) as exc_info:
        engine.calculate_positions(
            chart_datetime, location, objects=["Sun", "True Node"]
        )

    assert "years 1-3000 CE" in str(exc_info.value)


def test_chart_beyond_ephemeris_range_raises_value_error():
    """A chart beyond the bundled ephemeris range raises a clear ValueError.

    Previously every body was skipped with a MissingEphemerisWarning (only
    the analytic Mean Apogee survived) and the South Node lookup then raised
    a bare StopIteration.
    """
    engine = SwissEphemerisEngine()
    chart_datetime = ChartDateTime(
        utc_datetime=dt.datetime(3500, 1, 1, 12, 0, tzinfo=pytz.UTC),
        julian_day=2999409.0,
    )
    location = ChartLocation(latitude=0, longitude=0)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", MissingEphemerisWarning)
        with pytest.raises(ValueError) as exc_info:
            engine.calculate_positions(chart_datetime, location)

    message = str(exc_info.value)
    assert "3500-01-01" in message
    assert "years 1-3000 CE" in message


def test_chart_builder_beyond_ephemeris_range_raises_value_error():
    """The issue reproducer raises ValueError, not StopIteration."""
    from stellium import ChartBuilder, Native

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", MissingEphemerisWarning)
        with pytest.raises(ValueError) as exc_info:
            ChartBuilder.from_native(Native("3500-01-01 12:00", (0, 0))).calculate()

    assert "years 1-3000 CE" in str(exc_info.value)
