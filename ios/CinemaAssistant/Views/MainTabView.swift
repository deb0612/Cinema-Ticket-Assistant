import SwiftUI

@MainActor
struct MainTabView: View {

    @StateObject private var store = BookingTaskStore()

    var body: some View {

        TabView {

            BookingTaskListView(store: store)
                .tabItem {
                    Label(
                        "購票任務",
                        systemImage: "list.bullet"
                    )
                }

            ContentView()
                .tabItem {
                    Label(
                        "快速訂票",
                        systemImage: "ticket"
                    )
                }

            NavigationStack {

                Form {

                    Section("預設購票設定") {

                        ForEach(Cinema.allCases) { cinema in

                            LabeledContent(
                                cinema.rawValue,
                                value: "\(cinema.ticketType) \(cinema.ticketCount) 張"
                            )
                        }
                    }

                    Section("版本資訊") {

                        LabeledContent(
                            "Version",
                            value: AppVersion.displayVersion
                        )

                        LabeledContent(
                            "Platform",
                            value: "iOS"
                        )

                        LabeledContent(
                            "Mode",
                            value: "Standalone"
                        )
                    }
                }
                .navigationTitle("設定")
            }
            .tabItem {
                Label(
                    "設定",
                    systemImage: "gearshape"
                )
            }
        }
        .onAppear {
            LegacySettingsMigration.migrateIfNeeded(
                store: store
            )
        }
    }
}
