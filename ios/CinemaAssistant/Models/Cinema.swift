import Foundation

enum Cinema: String, CaseIterable, Identifiable, Codable {
    case vieshow = "威秀影城"
    case showtime = "秀泰影城"

    var id: String { rawValue }

    var ticketType: String {
        switch self {
        case .vieshow:
            return "愛心票"
        case .showtime:
            return "全票"
        }
    }

    var ticketCount: Int {
        switch self {
        case .vieshow:
            return 2
        case .showtime:
            return 1
        }
    }

    var website: String {
        switch self {
        case .vieshow:
            return "https://www.vscinemas.com.tw/"
        case .showtime:
            return "https://www.showtimes.com.tw/"
        }
    }
}
