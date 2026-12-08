import Foundation

@MainActor
enum LegacySettingsMigration {

    private static let migrationKey =
        "migration.v0.2.0.completed"

    static func migrateIfNeeded(
        store: BookingTaskStore
    ) {

        let defaults = UserDefaults.standard

        guard !defaults.bool(forKey: migrationKey) else {
            return
        }

        guard store.storageError == nil else {
            return
        }

        let movie = (
            defaults.string(forKey: "movie") ?? ""
        ).trimmingCharacters(
            in: .whitespacesAndNewlines
        )

        guard !movie.isEmpty else {

            defaults.set(true, forKey: migrationKey)
            return
        }

        let cinemaRaw =
            defaults.string(forKey: "cinema")
            ?? Cinema.vieshow.rawValue

        let cinema =
            Cinema(rawValue: cinemaRaw) ?? .vieshow

        let location =
            defaults.string(forKey: "location") ?? ""

        let seatPreference =
            defaults.string(forKey: "seatPreference")
            ?? "任意連號"

        let timestamp =
            defaults.double(forKey: "saleTimestamp")

        let saleDate = timestamp > 0
            ? Date(timeIntervalSince1970: timestamp)
            : Date().addingTimeInterval(3600)

        let alreadyExists = store.tasks.contains {

            $0.movie == movie &&
            $0.cinema == cinema &&
            $0.location == location &&
            $0.saleDate == saleDate
        }

        if alreadyExists {

            defaults.set(true, forKey: migrationKey)
            return
        }

        var task = BookingTask()

        task.movie = movie
        task.cinema = cinema
        task.location = location
        task.seatPreference = seatPreference
        task.saleDate = saleDate

        task.monitoring.enabled = false

        store.add(task)

        guard store.storageError == nil else {
            return
        }

        defaults.set(true, forKey: migrationKey)
    }
}
