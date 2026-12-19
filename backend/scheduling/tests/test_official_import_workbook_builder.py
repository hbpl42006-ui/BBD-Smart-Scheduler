from django.test import SimpleTestCase

from scheduling.management.commands.build_official_timetable_import import (
    Command,
    section_key,
)


class OfficialImportWorkbookBuilderTests(SimpleTestCase):
    def test_section_aliases_normalize_to_database_names(self):
        self.assertEqual(section_key('CSE(AI)2A'), 'CSAI2A')
        self.assertEqual(section_key('CSE(AIBC)2A'), 'AIBC2A')
        self.assertEqual(section_key('CS AIBC-1A'), 'AIBC1A')
        self.assertEqual(section_key('CS CCML1A'), 'CCML1A')

    def test_abbreviated_final_metadata_token_keeps_room_suffix(self):
        roster = [{'metadata': 'P/EG/AAD', 'course_code': 'RME5152'}]
        course, room, entry_type = Command._match_metadata('P/EG/AA/LGF011', roster)
        self.assertEqual(course['course_code'], 'RME5152')
        self.assertEqual(room, 'LGF011')
        self.assertEqual(entry_type, 'PRACTICAL')

    def test_room_attached_to_metadata_without_separator_is_parsed(self):
        roster = [{'metadata': 'L/BAI/AA', 'course_code': 'RCS5102'}]
        course, room, entry_type = Command._match_metadata('L/BAI/AA517', roster)
        self.assertEqual(course['course_code'], 'RCS5102')
        self.assertEqual(room, '517')
        self.assertEqual(entry_type, 'LECTURE')

    def test_reserved_activity_metadata_can_be_mapped_by_unique_offering(self):
        roster = [{'metadata': 'CC/AY', 'course_code': 'GE14241'}]
        course, room, entry_type = Command._match_metadata('CC/AY/CL/604', roster)
        self.assertEqual(course['course_code'], 'GE14241')
        self.assertEqual(room, 'CL/604')
        self.assertIsNone(entry_type)
