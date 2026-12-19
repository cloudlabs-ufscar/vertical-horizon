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

import collections

from django.urls import reverse
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from horizon import exceptions
from horizon import forms
from horizon import tables
from horizon.utils import memoized

from openstack_dashboard import api
from openstack_dashboard.dashboards.admin.vertical_flavors \
    import forms as vf_forms
from openstack_dashboard.dashboards.admin.vertical_flavors \
    import tables as vf_tables


INDEX_URL = 'horizon:admin:vertical_flavors:index'


class VerticalFlavor(object):
    """A flavor whose vCPUs can change live, for the table."""

    def __init__(self, flavor, extras, instances=None):
        self.id = flavor.id
        self.name = flavor.name
        self.vcpus_min = flavor.vcpus
        self.vcpus_max = api.nova.flavor_vcpus_max_from_extras(
            flavor.vcpus, extras)
        self.placement = extras.get(api.nova.VCPUS_PLACEMENT_SPEC)
        self.ram = flavor.ram
        self.disk = flavor.disk
        self.is_public = flavor.is_public
        self.instances = instances


def _vertical_flavors(request, flavors):
    result = []
    for flavor in flavors:
        extras = dict(getattr(flavor, 'extra_specs', None) or {})
        if api.nova.flavor_vcpus_max_from_extras(flavor.vcpus, extras):
            result.append((flavor, extras))
    return result


class IndexView(tables.DataTableView):
    table_class = vf_tables.VerticalFlavorsTable
    page_title = _("Vertical Flavors")

    def _count_instances(self):
        """Count instances per flavor (by ID or, for API >= 2.47, name)."""
        counts = collections.Counter()
        try:
            servers, _more = api.nova.server_list(
                self.request, search_opts={'all_tenants': True})
        except Exception:
            exceptions.handle(self.request,
                              _('Unable to count the instances per flavor.'),
                              ignore=True)
            return None
        for server in servers:
            flavor = getattr(server, 'flavor', None) or {}
            key = flavor.get('id') or flavor.get('original_name')
            if key:
                counts[key] += 1
        return counts

    def get_data(self):
        try:
            flavors = api.nova.flavor_list(self.request, is_public=None,
                                           get_extras=True)
        except Exception:
            exceptions.handle(self.request,
                              _('Unable to retrieve the flavors.'))
            return []
        vertical = _vertical_flavors(self.request, flavors)
        counts = self._count_instances() if vertical else None
        data = []
        for flavor, extras in vertical:
            instances = None
            if counts is not None:
                instances = counts.get(flavor.id, 0) or counts.get(
                    flavor.name, 0)
            data.append(VerticalFlavor(flavor, extras, instances))
        return sorted(data, key=lambda f: f.name)


class CreateView(forms.ModalFormView):
    form_class = vf_forms.CreateVerticalFlavorForm
    template_name = 'admin/vertical_flavors/create.html'
    modal_id = 'create_vertical_flavor_modal'
    submit_label = _("Create Vertical Flavor")
    submit_url = reverse_lazy('horizon:admin:vertical_flavors:create')
    success_url = reverse_lazy(INDEX_URL)
    page_title = _("Create Vertical Flavor")


class UpdateView(forms.ModalFormView):
    form_class = vf_forms.UpdateVerticalFlavorForm
    template_name = 'admin/vertical_flavors/update.html'
    modal_id = 'update_vertical_flavor_modal'
    submit_label = _("Save")
    submit_url = 'horizon:admin:vertical_flavors:update'
    success_url = reverse_lazy(INDEX_URL)
    page_title = _("Edit vCPU Limits")

    @memoized.memoized_method
    def get_object(self):
        flavor_id = self.kwargs['flavor_id']
        try:
            flavor = api.nova.flavor_get(self.request, flavor_id,
                                         get_extras=True)
            extras = api.nova.flavor_get_extras(self.request, flavor_id,
                                                raw=True, flavor=flavor)
            return VerticalFlavor(flavor, extras)
        except Exception:
            exceptions.handle(self.request,
                              _('Unable to retrieve the flavor.'),
                              redirect=reverse(INDEX_URL))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['flavor'] = self.get_object()
        context['submit_url'] = reverse(self.submit_url,
                                        args=[self.kwargs['flavor_id']])
        return context

    def get_initial(self):
        flavor = self.get_object()
        return {'flavor_id': flavor.id,
                'vcpus_min': flavor.vcpus_min,
                'vcpus_max': flavor.vcpus_max,
                'placement': flavor.placement or ''}
