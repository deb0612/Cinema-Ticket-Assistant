import SwiftUI

struct BookingBrowserView: View {

    let cinema: Cinema

    @Environment(\.dismiss)
    private var dismiss

    var body: some View {

        NavigationStack {

            Group {
                if let url = URL(string: cinema.website) {

                    BookingWebView(url: url)

                } else {

                    Text("無法開啟訂票網站")
                }
            }
            .navigationTitle(cinema.rawValue)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {

                ToolbarItem(placement: .cancellationAction) {

                    Button("關閉") {
                        dismiss()
                    }
                }
            }
        }
    }
}
