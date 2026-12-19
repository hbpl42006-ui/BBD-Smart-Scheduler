import pytest

from scheduling.source_cells import classify_source_cell, is_lib_free_period, source_day_status


@pytest.mark.parametrize('value', ['LIB', ' lib ', 'LiB'])
def test_exact_lib_token_is_free_period(value):
    assert classify_source_cell(value) == 'LIB_FREE_PERIOD'
    assert is_lib_free_period(value)


@pytest.mark.parametrize('value', [None, '', '   '])
def test_blank_cell_is_distinct_from_lib(value):
    assert classify_source_cell(value) == 'BLANK'
    assert not is_lib_free_period(value)


@pytest.mark.parametrize('value', ['LIBRARY', 'LIB/ROOM', 'LIBERAL', 'X-LIB', 'L I B', 'P/LIB/AA'])
def test_lib_substrings_and_course_metadata_are_not_free_periods(value):
    assert classify_source_cell(value) == 'SCHEDULED_ACTIVITY'
    assert not is_lib_free_period(value)


@pytest.mark.parametrize('value', ['L', 'U', 'N', 'C', 'H'])
def test_institutional_markers_are_not_lib(value):
    assert classify_source_cell(value) == 'INSTITUTIONAL_MARKER'
    assert not is_lib_free_period(value)


def test_weekly_off_day_is_separate_from_lib_and_blank_cells():
    assert source_day_status(2, 2) == 'WEEKLY_OFF'
    assert source_day_status(2, 4) == 'TEACHING_DAY'
    assert classify_source_cell('LIB') == 'LIB_FREE_PERIOD'
    assert classify_source_cell(None) == 'BLANK'


def test_lunch_is_not_mistaken_for_lib():
    # Lunch is determined from the institutional slot policy by the importer,
    # not inferred from either a blank cell or LIB marker.
    assert classify_source_cell('LIB') == 'LIB_FREE_PERIOD'
    assert classify_source_cell('L') == 'INSTITUTIONAL_MARKER'
    assert classify_source_cell('', is_break_slot=True) == 'LUNCH_OR_BREAK_SLOT'
    assert classify_source_cell('LIB', is_break_slot=True) == 'LIB_FREE_PERIOD'

