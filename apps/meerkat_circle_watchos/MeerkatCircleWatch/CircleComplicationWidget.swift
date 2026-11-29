import SwiftUI
import WidgetKit

struct CircleComplicationEntry: TimelineEntry {
    let date: Date
    let label: String
}

struct CircleComplicationProvider: TimelineProvider {
    func placeholder(in context: Context) -> CircleComplicationEntry {
        CircleComplicationEntry(date: Date(), label: "Circle")
    }

    func getSnapshot(in context: Context, completion: @escaping (CircleComplicationEntry) -> Void) {
        completion(CircleComplicationEntry(date: Date(), label: "I'm Here"))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<CircleComplicationEntry>) -> Void) {
        let entry = CircleComplicationEntry(date: Date(), label: "Circle")
        let next = Calendar.current.date(byAdding: .hour, value: 1, to: Date()) ?? Date()
        completion(Timeline(entries: [entry], policy: .after(next)))
    }
}

struct CircleComplicationView: View {
    var entry: CircleComplicationEntry

    var body: some View {
        VStack(spacing: 2) {
            Image(systemName: "location.circle.fill")
                .font(.title3)
                .foregroundStyle(.green)
            Text(entry.label)
                .font(.system(size: 9, weight: .bold))
        }
        .containerBackground(.black, for: .widget)
    }
}

@main
struct CircleComplicationWidget: Widget {
    let kind: String = "MeerkatCircleComplication"

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: CircleComplicationProvider()) { entry in
            CircleComplicationView(entry: entry)
        }
        .configurationDisplayName("Meerkat Circle")
        .description("1-tap shortcut on your Apple Watch face to send I'm Here or SOS to your family.")
        .supportedFamilies([.accessoryCircular, .accessoryCorner, .accessoryRectangular])
    }
}
