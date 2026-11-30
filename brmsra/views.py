from django.db.models import Q
from django.shortcuts import render, redirect
from mainmenu.views import pagination
from .forms import *
from .models import *


def brmplans(request):

    errors = None
    queryset = BRMPlans.objects.all()

    # Load selection criteria from session if available
    if request.method == "POST":
        selection_criteria = BRMPlansSelect(request.POST)
        if selection_criteria.is_valid():
            # Save criteria to session
            request.session["brmplans_selection_criteria"] = request.POST.dict()
            return redirect(request.path_info)
    else:
        # Initialize form with session-stored data or empty if none available
        form_data = request.session.get("brmplans_selection_criteria", None)
        selection_criteria = BRMPlansSelect(form_data)

    # Filter queryset based on selection criteria
    if selection_criteria.is_valid():
        # queryset = Image.objects.all()
        queryset = brmplans_query_build(selection_criteria.cleaned_data)

    queryset = pagination(request, queryset, 27)

    context = {
        "selection_criteria": selection_criteria,
        "errors": errors,
        "queryset": queryset,
    }

    return render(request, "brmsra/brmplans.html", context)


def brmplans_query_build(selection_criteria):

    conditions = Q()
    cleandata = selection_criteria

    if "reference_number" in cleandata and cleandata["reference_number"]:
        conditions &= Q(reference_number__icontains=cleandata["reference_number"])

    if "location" in cleandata and cleandata["location"]:
        conditions &= Q(location__icontains=cleandata["location"])

    if "description" in cleandata and cleandata["description"]:
        conditions &= Q(description__icontains=cleandata["description"])

    queryset = BRMPlans.objects.filter(conditions).order_by("reference_number")
    return queryset


def brmplan(request, plan_id):
    plan = BRMPlans.objects.get(id=plan_id)
    context = {"plan": plan}
    return render(request, "brmsra/brmplan.html", context)

def brmphotos(request):

    errors = None
    queryset = BRMPhotos.objects.all()

    # Load selection criteria from session if available
    if request.method == "POST":
        selection_criteria = BRMPhotosSelect(request.POST)
        if selection_criteria.is_valid():
            # Save criteria to session
            request.session["brmphotos_selection_criteria"] = request.POST.dict()
            return redirect(request.path_info)
    else:
        # Initialize form with session-stored data or empty if none available
        form_data = request.session.get("brmphotos_selection_criteria", None)
        selection_criteria = BRMPhotosSelect(form_data)

    # Filter queryset based on selection criteria
    if selection_criteria.is_valid():
        # queryset = Image.objects.all()
        queryset = brmphotos_query_build(selection_criteria.cleaned_data)

    queryset = pagination(request, queryset, 27)

    context = {
        "selection_criteria": selection_criteria,
        "errors": errors,
        "queryset": queryset,
    }

    return render(request, "brmsra/brmphotos.html", context)


def brmphotos_query_build(selection_criteria):

    conditions = Q()
    cleandata = selection_criteria

    if "reference_number" in cleandata and cleandata["reference_number"]:
        conditions &= Q(reference_number__icontains=cleandata["reference_number"])

    if "location_name" in cleandata and cleandata["location_name"]:
        conditions &= Q(location_name__icontains=cleandata["location_name"]) | Q(
            location__name__icontains=cleandata["location_name"]
        ) | Q(location__wikiname__icontains=cleandata["location_name"])

    if "photographer" in cleandata and cleandata["photographer"]:
        conditions &= Q(photographer__icontains=cleandata["photographer"])

    queryset = BRMPhotos.objects.filter(conditions).order_by("reference_number")
    return queryset


def brmphoto(request, photo_id):
    photo = BRMPhotos.objects.get(id=photo_id)
    context = {"photo": photo}
    return render(request, "brmsra/brmphoto.html", context)