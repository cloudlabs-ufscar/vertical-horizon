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

from django.template import defaultfilters as filters
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext_lazy

from horizon import tables
from horizon.templatetags import sizeformat

from openstack_dashboard import api


class CreateVerticalFlavor(tables.LinkAction):
    name = "create"
    verbose_name = _("Create Vertical Flavor")
    url = "horizon:admin:vertical_flavors:create"
    classes = ("ajax-modal",)
    policy_rules = (("compute", "os_compute_api:os-flavor-manage:create"),)
    icon = "plus"


class EditVcpusMax(tables.LinkAction):
    name = "update"
    verbose_name = _("Edit vCPU Limits")
    url = "horizon:admin:vertical_flavors:update"
    classes = ("ajax-modal",)
    policy_rules = (("compute", "os_compute_api:os-flavor-extra-specs:update"),)
    icon = "pencil"


class DeleteVerticalFlavor(tables.DeleteAction):
    policy_rules = (("compute", "os_compute_api:os-flavor-manage:delete"),)

    @staticmethod
    def action_present(count):
        return ngettext_lazy(
            "Delete Vertical Flavor",
            "Delete Vertical Flavors",
            count
        )

    @staticmethod
    def action_past(count):
        return ngettext_lazy(
            "Deleted Vertical Flavor",
            "Deleted Vertical Flavors",
            count
        )

    def delete(self, request, obj_id):
        api.nova.flavor_delete(request, obj_id)


def get_vcpus_range(flavor):
    return "%s – %s" % (flavor.vcpus_min, flavor.vcpus_max)


def get_ram(flavor):
    return sizeformat.mb_float_format(flavor.ram)


def get_disk(flavor):
    return _("%s GB") % (flavor.disk or 0)


def get_placement(flavor):
    if flavor.placement:
        return flavor.placement
    return _("default (nova.conf)")


class VerticalFlavorsTable(tables.DataTable):
    name = tables.WrappingColumn('name', verbose_name=_('Flavor Name'))
    vcpus = tables.Column(get_vcpus_range, verbose_name=_('vCPUs (min – max)'))
    placement = tables.Column(get_placement,
                              verbose_name=_('VCPU allocation in Placement'))
    ram = tables.Column(get_ram, verbose_name=_('RAM'),
                        attrs={'data-type': 'size'})
    disk = tables.Column(get_disk, verbose_name=_('Root Disk'),
                         attrs={'data-type': 'size'})
    public = tables.Column("is_public", verbose_name=_("Public"),
                           empty_value=False,
                           filters=(filters.yesno, filters.capfirst))
    instances = tables.Column('instances', verbose_name=_('Instances'),
                              empty_value='-')
    flavor_id = tables.Column('id', verbose_name=_('ID'))

    class Meta(object):
        name = "vertical_flavors"
        verbose_name = _("Vertical Flavors")
        table_actions = (CreateVerticalFlavor, DeleteVerticalFlavor)
        row_actions = (EditVcpusMax, DeleteVerticalFlavor)
