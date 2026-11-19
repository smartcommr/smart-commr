"""factory-boy factories for mobilization tests."""

import factory
from factory.django import DjangoModelFactory

from mobilization.enums import Level
from mobilization.models import Mobilizer, MobilizerScreening, Stakeholder
from mobilization.services import QuadrantService


class MobilizerFactory(DjangoModelFactory):
    class Meta:
        model = Mobilizer

    name = factory.Sequence(lambda n: f"Mobilizer {n}")
    phone = factory.Sequence(lambda n: f"0803000{n:04d}")


class MobilizerScreeningFactory(DjangoModelFactory):
    class Meta:
        model = MobilizerScreening

    name = factory.Sequence(lambda n: f"Screenee {n}")
    phone = factory.Sequence(lambda n: f"0805000{n:04d}")
    experience_band = "5-10"
    qualifications = factory.LazyFunction(lambda: ["hnd_bsc"])
    languages = factory.LazyFunction(lambda: ["hausa", "english"])


class StakeholderFactory(DjangoModelFactory):
    class Meta:
        model = Stakeholder

    name = factory.Sequence(lambda n: f"Stakeholder {n}")
    influence_level = Level.HIGH
    interest_level = Level.HIGH
    reason = "Key decision maker"

    @factory.lazy_attribute
    def quadrant(self):
        return QuadrantService.derive(self.influence_level, self.interest_level)
