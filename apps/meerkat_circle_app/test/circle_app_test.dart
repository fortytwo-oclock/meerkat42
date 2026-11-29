import 'package:flutter_test/flutter_test.dart';
import 'package:meerkat_circle_app/core/circle_models.dart';
import 'package:meerkat_circle_app/main.dart';

void main() {
  test('1-payer Circle plan catalog matches Family (\$4.99/\$49, 6) & Extended (\$8.99/\$89, 15)', () {
    expect(kCirclePlans.length, 2);
    final family = kCirclePlans[0];
    expect(family.tier, 'family_circle');
    expect(family.maxMembers, 6);
    expect(family.monthlyPriceUsd, 4.99);
    expect(family.yearlyPriceUsd, 49.0);

    final extended = kCirclePlans[1];
    expect(extended.tier, 'extended_circle');
    expect(extended.maxMembers, 15);
    expect(extended.monthlyPriceUsd, 8.99);
    expect(extended.yearlyPriceUsd, 89.0);
  });

  test('CircleDetail formats 6-character invite code and parses members/places', () {
    final detail = CircleDetail.fromJson({
      'id': 'cir-1',
      'name': 'Rivera Family',
      'invite_code': 'MK7F4Q',
      'client_group': 'circle-rivera',
      'plan': {'tier': 'family_circle', 'title': 'Family Circle', 'history_hours': 168},
      'member_count': 2,
      'max_members': 6,
      'seats_remaining': 4,
      'is_payer': true,
      'my_member_id': 'mem-1',
      'my_sharing_enabled': true,
      'members': [
        {
          'id': 'mem-1',
          'display_name': 'Maya Rivera',
          'email': 'maya@example.com',
          'initials': 'MR',
          'avatar_color': '#10b981',
          'role': 'owner',
          'is_payer': true,
          'sharing_enabled': true,
          'status': 'ONLINE',
          'battery_pct': 88.0,
          'location': {'lat': 37.7749, 'lon': -122.4194, 'zone': 'Home'},
        },
      ],
      'places': [
        {
          'id': 'pl-1',
          'name': 'Home',
          'lat': 37.7749,
          'lon': -122.4194,
          'radius_m': 200,
          'alert_on_enter': true,
          'alert_on_exit': true,
        },
      ],
      'recent_events': [],
    });

    expect(detail.formattedInviteCode, 'MK7 · F4Q');
    expect(detail.maxMembers, 6);
    expect(detail.seatsRemaining, 4);
    expect(detail.members.first.location?.zone, 'Home');
    expect(detail.places.first.name, 'Home');
  });

  testWidgets('MeerkatCircleApp renders Clerk sign-in welcome screen', (tester) async {
    await tester.pumpWidget(const MeerkatCircleApp());
    await tester.pumpAndSettle();

    expect(find.text('Meerkat Circle'), findsOneWidget);
    expect(
      find.text('Continue with OpenMeerkat Account (Clerk)'),
      findsOneWidget,
    );
  });
}
