import unittest
from pydantic import ValidationError
from main import Person

class RegistrationFieldsTests(unittest.TestCase):
    def person(self, **changes):
        return Person(**{'name':'Test Student','registration_number':'23B81A4626','department':'CSE','unique_id':'2023ENG111110026',**changes})

    def test_registration_number_is_sufficient(self):
        self.assertEqual(self.person().roll_number,'23B81A4626')

    def test_hostel_room_required_for_both_hostels(self):
        for residence in ('boys_hostel','girls_hostel'):
            with self.assertRaises(ValidationError): self.person(residence=residence)
            with self.assertRaises(ValidationError): self.person(residence=residence,room_number='  ')
            self.assertEqual(self.person(residence=residence,room_number=' B-204 ').room_number,'B-204')

    def test_day_scholar_and_staff_clear_room(self):
        self.assertEqual(self.person(room_number='B-204').room_number,'')
        staff=self.person(person_type='teaching',roll_number='EMP123',designation='Professor',room_number='B-204')
        self.assertEqual(staff.roll_number,'EMP123')
        self.assertEqual(staff.room_number,'')
