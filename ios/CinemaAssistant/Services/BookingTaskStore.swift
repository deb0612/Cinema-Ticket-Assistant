import Foundation
import Combine

@MainActor
final class BookingTaskStore: ObservableObject {

    @Published private(set) var tasks: [BookingTask] = []

    @Published private(set) var storageError: String?

    private let storageKey = "bookingTasks.v1"

    init() {
        load()
    }

    func add(_ task: BookingTask) {
        tasks.append(task)
        save()
    }

    func update(_ task: BookingTask) {
        guard let index = tasks.firstIndex(
            where: { $0.id == task.id }
        ) else {
            return
        }

        var updatedTask = task
        updatedTask.updatedAt = Date()

        tasks[index] = updatedTask
        save()
    }

    func delete(id: UUID) {
        tasks.removeAll { $0.id == id }
        save()
    }

    func load() {
        guard let data = UserDefaults.standard.data(
            forKey: storageKey
        ) else {
            return
        }

        do {
            tasks = try JSONDecoder().decode(
                [BookingTask].self,
                from: data
            )
            storageError = nil
        } catch {
            storageError = error.localizedDescription
        }
    }

    func save() {
        guard storageError == nil else {
            return
        }

        do {
            let data = try JSONEncoder().encode(tasks)

            UserDefaults.standard.set(
                data,
                forKey: storageKey
            )

            storageError = nil

        } catch {
            storageError = error.localizedDescription
        }
    }
}
