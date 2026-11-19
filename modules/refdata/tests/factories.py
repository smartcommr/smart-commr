"""factory-boy factories for refdata tests."""

import factory
from factory.django import DjangoModelFactory

from refdata.models import LGA, Country, ExternalOrganization, HealthFacility, OptionItem, OptionList, RegulatoryAuthority, Settlement, State, Ward


class CountryFactory(DjangoModelFactory):
    class Meta:
        model = Country

    code = factory.Sequence(lambda n: f"C{n}")
    name_en = factory.Sequence(lambda n: f"Country {n}")


class StateFactory(DjangoModelFactory):
    class Meta:
        model = State

    country = factory.SubFactory(CountryFactory)
    code = factory.Sequence(lambda n: f"ST{n}")
    name_en = factory.Sequence(lambda n: f"State {n}")


class LGAFactory(DjangoModelFactory):
    class Meta:
        model = LGA

    state = factory.SubFactory(StateFactory)
    code = factory.Sequence(lambda n: f"LG{n}")
    name_en = factory.Sequence(lambda n: f"LGA {n}")


class WardFactory(DjangoModelFactory):
    class Meta:
        model = Ward

    lga = factory.SubFactory(LGAFactory)
    code = factory.Sequence(lambda n: f"WD{n}")
    name_en = factory.Sequence(lambda n: f"Ward {n}")


class SettlementFactory(DjangoModelFactory):
    class Meta:
        model = Settlement

    ward = factory.SubFactory(WardFactory)
    code = factory.Sequence(lambda n: f"SE{n}")
    name_en = factory.Sequence(lambda n: f"Settlement {n}")


class OptionListFactory(DjangoModelFactory):
    class Meta:
        model = OptionList

    code = factory.Sequence(lambda n: f"list_{n}")
    name = factory.Sequence(lambda n: f"List {n}")


class OptionItemFactory(DjangoModelFactory):
    class Meta:
        model = OptionItem

    option_list = factory.SubFactory(OptionListFactory)
    code = factory.Sequence(lambda n: f"item_{n}")
    label_en = factory.Sequence(lambda n: f"Item {n}")


class RegulatoryAuthorityFactory(DjangoModelFactory):
    class Meta:
        model = RegulatoryAuthority

    code = factory.Sequence(lambda n: f"RA{n}")
    name_en = factory.Sequence(lambda n: f"Authority {n}")


class ExternalOrganizationFactory(DjangoModelFactory):
    class Meta:
        model = ExternalOrganization

    code = factory.Sequence(lambda n: f"ORG{n}")
    name_en = factory.Sequence(lambda n: f"Organization {n}")


class HealthFacilityFactory(DjangoModelFactory):
    class Meta:
        model = HealthFacility

    code = factory.Sequence(lambda n: f"HF{n}")
    name_en = factory.Sequence(lambda n: f"Facility {n}")
