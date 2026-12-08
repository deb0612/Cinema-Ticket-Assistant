import Foundation

enum BookingTaskStatus: String, Codable, CaseIterable {
    case pending = "等待開賣"
    case monitoring = "監測中"
    case available = "發現空位"
    case paused = "已暫停"
    case completed = "購票完成"
    case expired = "已結束"
    case failed = "發生錯誤"
}

struct BookingTask: Identifiable, Codable {

    var id: UUID = UUID()

    var cinema: Cinema = .vieshow

    var movie: String = ""

    var location: String = ""

    var alternativeLocations: [String] = []

    var preferredShowtimes: [Date] = []

    var seatPreference: String = "任意連號"

    var saleDate: Date = Date()
        .addingTimeInterval(3600)

    var priority: Int = 1

    var bonusPriority: Bool = false

    var bonusNotes: String = ""

    var monitoring: MonitoringSettings =
        MonitoringSettings()

    var status: BookingTaskStatus = .pending

    var createdAt: Date = Date()

    var updatedAt: Date = Date()

    var ticketType: String {
        cinema.ticketType
    }

    var ticketCount: Int {
        cinema.ticketCount
    }

    var requiresAdjacentSeats: Bool {
        ticketCount > 1 &&
        monitoring.requireAdjacentSeats &&
        seatPreference != "不連號亦可"
    }

    var displayName: String {
        movie.isEmpty ? "未命名購票任務" : movie
    }
}
