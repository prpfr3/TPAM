from django.http import JsonResponse
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db.models import Q
from django.views.decorators.csrf import csrf_exempt

from rest_framework import generics, permissions, status
from rest_framework.parsers import JSONParser
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.decorators import api_view  # For Function Based Views
from rest_framework.views import APIView  # For Class Based Views

from people.models import Person
from companies.models import Manufacturer
from locations.models import Location
from .serializers import ManufacturerSerializer, PersonSerializer, LocationSerializer

from rest_framework.decorators import authentication_classes, permission_classes
from rest_framework.authentication import TokenAuthentication
from rest_framework.permissions import IsAuthenticated


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def manufacturer(request, string):

    if request.method == "GET":
        try:
            # Search for manufacturers with a name containing the string 'string'
            manufacturers = Manufacturer.objects.filter(name__icontains=string)
            if not manufacturers.exists():
                return Response(
                    {"error": "No manufacturers found with the given name"},
                    status=status.HTTP_404_NOT_FOUND,
                )

            serializer = ManufacturerSerializer(manufacturers, many=True)
            return Response(serializer.data)

        except Exception as e:
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    else:
        return Response(
            {"error": "Invalid request method"},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def location(request, string):
    matching_locations = list(
        Location.objects.filter(
            Q(name__icontains=string)
            | Q(wikiname__icontains=string)
            | Q(namealt__icontains=string)
        ).order_by("name", "wikiname")
    )

    if not matching_locations:
        return Response(
            {"error": "No locations found with the given name"},
            status=status.HTTP_404_NOT_FOUND,
        )

    return Response(
        [
            {
                "id": matching_location.pk,
                "name": matching_location.display_name,
                "wikislug": matching_location.wikislug,
            }
            for matching_location in matching_locations
        ]
    )


"""
Registers a user for the first time and provides a token. API call:-
curl -X POST http://localhost:8000/api/register/ -H "content-type: application/json" -d "{\"username\":\"paulf2\", \"password\":\"passwordhere\"}"
"""


@csrf_exempt
def register(request):
    print("Register request received:", request.method)  # Debugging statement
    if request.method == "POST":
        try:
            data = JSONParser().parse(request)

            # Check if username already exists
            if User.objects.filter(username=data["username"]).exists():
                return JsonResponse(
                    {"error": "User name taken; please try another one"}, status=400
                )

            user = User.objects.create_user(data["username"], password=data["password"])
            user.save()
            token = Token.objects.create(user=user)
            print("Token created:", token.key)  # Debugging statement
            return JsonResponse({"token": str(token)}, status=201)
        except Exception as e:
            print("Exception occurred:", e)  # Debugging statement
            return JsonResponse(
                {"error": "An error occurred while registering"}, status=500
            )

    return JsonResponse({"error": "Invalid request method"}, status=405)


"""
For a userid with no or a forgotten token id:-
curl -X POST http://localhost:8000/api/login/ -H "content-type: application/json" -d "{\"username\":\"paulf2\", \"password\":\"passwordhere\"}"
"""


@csrf_exempt
def login(request):

    if request.method == "POST":
        data = JSONParser().parse(request)
        user = authenticate(
            request, username=data["username"], password=data["password"]
        )
        if user is None:
            return JsonResponse(
                {"error": "Could not login. Please check username and password"},
                status=400,
            )

        try:
            token = Token.objects.get(user=user)
        except Exception:
            token = Token.objects.create(user=user)
        return JsonResponse({"token": str(token)}, status=200)


"""
To make a token based API call:-
curl http://localhost:8000/api/manufacturers/ -H "Authorization: Token 00cee603ce74d1f0c9708500eee814c72215778a"
"""


# Class Based View from https://www.django-rest-framework.org/tutorial/3-class-based-views/
# Not used at present as does not offer the PUT/update method in the API screen
class Manufacturers(APIView):
    """
    List all manufacturers, or create a new manufacturer.
    """

    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get(self, request, format=None):
        manufacturers = Manufacturer.objects.all()
        serializer = ManufacturerSerializer(manufacturers, many=True)
        return Response(serializer.data)

    def post(self, request, format=None):
        serializer = ManufacturerSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# Function Based View approach

@api_view(["GET", "POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def manufacturers(request):

    if request.method == "GET":
        manufacturers = Manufacturer.objects.all()
        serializer = ManufacturerSerializer(manufacturers, many=True)
        return Response(serializer.data)

    if request.method == "POST":
        serializer = ManufacturerSerializer(data=request.data)

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(["GET", "POST"])
def persons(request):

    if request.method == "GET":
        persons = Person.objects.all()
        serializer = PersonSerializer(persons, many=True)
        return Response(serializer.data)

    if request.method == "POST":
        serializer = PersonSerializer(data=request.data)

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(["GET", "POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def locations(request):

    if request.method == "GET":
        locations = Location.objects.all()
        serializer = LocationSerializer(locations, many=True)
        return Response(serializer.data)

    if request.method == "POST":
        serializer = LocationSerializer(data=request.data)

        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)