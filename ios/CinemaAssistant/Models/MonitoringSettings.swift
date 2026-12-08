import Foundation

struct MonitoringSettings: Codable, Equatable {

    var enabled: Bool = false

    var intervalSeconds: Int = 60

    var durationHours: Int = 6

    var requireAdjacentSeats: Bool = true

    var soundEnabled: Bool = true

    var notificationEnabled: Bool = true

    var stopOnMatch: Bool = true

    var pauseOnRateLimit: Bool = true

    var pauseOnCaptcha: Bool = true

    var stopAfterPurchase: Bool = true

    static let allowedIntervals = [
        60, 120, 180, 300
    ]

    static let allowedDurations = [
        1, 3, 6, 12, 24
    ]

    var estimatedCheckCount: Int {
        durationHours * 3600 / max(1, intervalSeconds)
    }
}
