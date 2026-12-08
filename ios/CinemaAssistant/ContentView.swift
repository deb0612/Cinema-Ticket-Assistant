import SwiftUI

struct ContentView: View {

    @AppStorage("cinema")
    private var cinemaRaw = Cinema.vieshow.rawValue

    @AppStorage("movie")
    private var movie = ""

    @AppStorage("location")
    private var location = ""

    @AppStorage("seatPreference")
    private var seatPreference = "任意連號"

    @AppStorage("saleTimestamp")
    private var saleTimestamp = 0.0

    @State private var now = Date()

    @State private var showBookingBrowser = false

    @Environment(\.openURL)
    private var openURL

    private let timer = Timer.publish(
        every: 1,
        on: .main,
        in: .common
    ).autoconnect()

    private var cinema: Cinema {
        Cinema(rawValue: cinemaRaw) ?? .vieshow
    }

    private var saleDate: Binding<Date> {
        Binding(
            get: {
                Date(timeIntervalSince1970: saleTimestamp)
            },
            set: {
                saleTimestamp = $0.timeIntervalSince1970
            }
        )
    }

    private var countdown: String {
        let remaining = max(
            0,
            Int(saleTimestamp - now.timeIntervalSince1970)
        )

        let days = remaining / 86400
        let hours = (remaining % 86400) / 3600
        let minutes = (remaining % 3600) / 60
        let seconds = remaining % 60

        return String(
            format: "%d天 %02d:%02d:%02d",
            days, hours, minutes, seconds
        )
    }

    var body: some View {
        NavigationStack {
            Form {

                Section("影城選擇") {
                    Picker("影城", selection: $cinemaRaw) {
                        ForEach(Cinema.allCases) { item in
                            Text(item.rawValue)
                                .tag(item.rawValue)
                        }
                    }
                    .pickerStyle(.segmented)

                    LabeledContent("票種", value: cinema.ticketType)

                    LabeledContent(
                        "購票張數",
                        value: "\(cinema.ticketCount) 張"
                    )
                }

                Section("電影設定") {
                    TextField("電影名稱", text: $movie)
                    TextField("影城據點", text: $location)

                    Picker("座位偏好", selection: $seatPreference) {
                        Text("中央偏後連號")
                            .tag("中央偏後連號")

                        Text("任意連號")
                            .tag("任意連號")

                        Text("不連號亦可")
                            .tag("不連號亦可")
                    }
                }

                Section("開賣時間") {
                    DatePicker(
                        "開賣日期與時間",
                        selection: saleDate
                    )

                    VStack(spacing: 10) {
                        Text("開賣倒數")
                            .font(.caption)
                            .foregroundStyle(.secondary)

                        Text(countdown)
                            .font(.system(
                                size: 28,
                                weight: .bold,
                                design: .monospaced
                            ))
                            .foregroundStyle(.blue)

                        Text(
                            saleTimestamp <= now.timeIntervalSince1970
                            ? "已到設定時間"
                            : "等待開賣"
                        )
                        .font(.caption)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                }

                Section("訂票操作") {

                    Button {
                        showBookingBrowser = true
                    } label: {
                        Label(
                            "開啟內建訂票瀏覽器",
                            systemImage: "ticket.fill"
                        )
                        .frame(maxWidth: .infinity)
                    }

                    Button {
                        if let url = URL(string: cinema.website) {
                            openURL(url)
                        }
                    } label: {
                        Label(
                            "前往官方訂票網站",
                            systemImage: "ticket"
                        )
                        .frame(maxWidth: .infinity)
                    }
                }

                Section("版本資訊") {
                    LabeledContent("Version", value: AppVersion.displayVersion)
                    LabeledContent("Platform", value: "iOS")
                    LabeledContent("Mode", value: "Standalone")
                }
            }
            .navigationTitle("電影搶票助手")
            .sheet(isPresented: $showBookingBrowser) {
                BookingBrowserView(cinema: cinema)
            }
            .onReceive(timer) { value in
                now = value
            }
            .onAppear {
                if saleTimestamp == 0 {
                    saleTimestamp = Date()
                        .addingTimeInterval(3600)
                        .timeIntervalSince1970
                }
            }
        }
    }
}
