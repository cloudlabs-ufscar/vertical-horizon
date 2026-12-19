# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

from django.conf import settings
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from horizon import exceptions
from horizon import forms
from horizon import messages

from openstack_dashboard import api


INDEX_URL = 'horizon:admin:vertical_flavors:index'

PLACEMENT_CHOICES = (
    ('', _("Default (nova.conf [compute] vcpus_placement_strategy)")),
    ('current', _("current: allocate the vCPUs the instance has now "
                  "(density)")),
    ('max', _("max: allocate the maximum (growing never fails for "
              "capacity)")),
)


def _max_vcpus_limit():
    """Optional cap for hw:vcpus_max (0 or unset: no cap).

    Mirrors nova's [compute] max_vcpus_per_instance.
    """
    return settings.VERTICAL_SCALING_MAX_VCPUS or 0


def _check_vcpus_range(vcpus_min, vcpus_max):
    if vcpus_min is None or vcpus_max is None:
        return
    if vcpus_max <= vcpus_min:
        raise ValidationError(
            _('The maximum vCPUs must be greater than the minimum: a '
              'vertical flavor must be able to grow.'))
    limit = _max_vcpus_limit()
    if limit and vcpus_max > limit:
        raise ValidationError(
            _('The maximum vCPUs cannot exceed %d.') % limit)


class CreateVerticalFlavorForm(forms.SelfHandlingForm):
    """Create a vertical flavor in one step.

    The flavor vcpus is the minimum (the instance boots with it) and
    hw:vcpus_max is the maximum it can have live.
    """
    name = forms.CharField(label=_("Name"), max_length=255)
    flavor_id = forms.CharField(
        label=_("ID"), max_length=255, required=False, initial='auto',
        help_text=_('Flavor ID; "auto" generates a UUID.'))
    vcpus_min = forms.IntegerField(
        label=_("Minimum vCPUs"), min_value=1,
        help_text=_("vCPUs the instance boots with. vCPUs present at boot "
                    "cannot be removed live, so this is the minimum."))
    vcpus_max = forms.IntegerField(
        label=_("Maximum vCPUs"), min_value=2,
        help_text=_("Ceiling of vCPUs the instance can have live "
                    "(hw:vcpus_max)."))
    memory_mb = forms.IntegerField(label=_("RAM (MB)"), min_value=1)
    disk_gb = forms.IntegerField(label=_("Root Disk (GB)"), min_value=0)
    eph_gb = forms.IntegerField(label=_("Ephemeral Disk (GB)"),
                                min_value=0, initial=0, required=False)
    swap_mb = forms.IntegerField(label=_("Swap Disk (MB)"),
                                 min_value=0, initial=0, required=False)
    placement = forms.ThemableChoiceField(
        label=_("VCPU allocation in Placement"), required=False,
        choices=PLACEMENT_CHOICES)
    is_public = forms.BooleanField(
        label=_("Public"), required=False, initial=True,
        help_text=_("Uncheck to restrict the flavor to the projects "
                    "selected below."))
    projects = forms.MultipleChoiceField(
        label=_("Projects with access"), required=False,
        widget=forms.ThemableCheckboxSelectMultiple)

    def __init__(self, request, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        try:
            projects, _more = api.keystone.tenant_list(request)
            self.fields['projects'].choices = sorted(
                ((p.id, p.name) for p in projects if p.enabled),
                key=lambda c: c[1])
        except Exception:
            self.fields['projects'].choices = []
            exceptions.handle(request, _('Unable to retrieve the projects.'),
                              ignore=True)

    def clean(self):
        cleaned = super().clean()
        _check_vcpus_range(cleaned.get('vcpus_min'), cleaned.get('vcpus_max'))
        return cleaned

    def handle(self, request, data):
        flavor_id = (data.get('flavor_id') or 'auto').strip() or 'auto'
        try:
            flavor = api.nova.flavor_create(
                request, data['name'], data['memory_mb'], data['vcpus_min'],
                data['disk_gb'], flavorid=flavor_id,
                ephemeral=data.get('eph_gb') or 0,
                swap=data.get('swap_mb') or 0,
                is_public=data.get('is_public', False))
        except Exception:
            exceptions.handle(request, _('Unable to create the flavor.'))
            return False

        try:
            specs = {api.nova.VCPUS_MAX_SPEC: str(data['vcpus_max'])}
            if data.get('placement'):
                specs[api.nova.VCPUS_PLACEMENT_SPEC] = data['placement']
            api.nova.flavor_extra_set(request, flavor.id, specs)
            if not data.get('is_public'):
                for project in data.get('projects') or []:
                    api.nova.add_tenant_to_flavor(request, flavor.id, project)
        except Exception:
            # Never leave a "half vertical" flavor behind.
            try:
                api.nova.flavor_delete(request, flavor.id)
            except Exception:
                exceptions.handle(
                    request, _('Unable to delete the incomplete flavor %s.')
                    % flavor.id, ignore=True)
            exceptions.handle(
                request, _('Unable to set the vertical scaling limits of '
                           'the flavor; it was not created.'))
            return False

        messages.success(request,
                         _('Created vertical flavor "%(name)s" '
                           '(%(min)s to %(max)s vCPUs).') %
                         {'name': data['name'], 'min': data['vcpus_min'],
                          'max': data['vcpus_max']})
        return flavor


class UpdateVerticalFlavorForm(forms.SelfHandlingForm):
    """Change the live vCPU ceiling and Placement strategy of a flavor."""
    flavor_id = forms.CharField(widget=forms.HiddenInput())
    vcpus_min = forms.IntegerField(
        label=_("Minimum vCPUs"), required=False,
        widget=forms.NumberInput(attrs={'readonly': 'readonly'}),
        help_text=_("The flavor vcpus; flavors cannot change it."))
    vcpus_max = forms.IntegerField(label=_("Maximum vCPUs"), min_value=2)
    placement = forms.ThemableChoiceField(
        label=_("VCPU allocation in Placement"), required=False,
        choices=PLACEMENT_CHOICES)

    def clean(self):
        cleaned = super().clean()
        _check_vcpus_range(self.initial.get('vcpus_min'),
                           cleaned.get('vcpus_max'))
        return cleaned

    def handle(self, request, data):
        flavor_id = data['flavor_id']
        try:
            specs = {api.nova.VCPUS_MAX_SPEC: str(data['vcpus_max'])}
            if data.get('placement'):
                specs[api.nova.VCPUS_PLACEMENT_SPEC] = data['placement']
            api.nova.flavor_extra_set(request, flavor_id, specs)
            if (not data.get('placement') and
                    self.initial.get('placement')):
                api.nova.flavor_extra_delete(
                    request, flavor_id, [api.nova.VCPUS_PLACEMENT_SPEC])
            messages.success(
                request,
                _('Updated the vertical scaling limits of flavor %s. '
                  'Existing instances keep the limits they were created '
                  'with.') % flavor_id)
            return True
        except Exception:
            exceptions.handle(request,
                              _('Unable to update the flavor.'),
                              redirect=reverse(INDEX_URL))
