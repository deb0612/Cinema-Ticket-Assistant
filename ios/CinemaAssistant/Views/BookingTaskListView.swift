import SwiftUI

struct BookingTaskListView: View {

    @ObservedObject var store: BookingTaskStore

    @State private var now = Date()

    @State private var browserTask: BookingTask?

    @State private var showNewTask = false

    @State private var editingTask: BookingTask?

    private let timer = Timer.publish(
        every: 1,
        on: .main,
        in: .common
    ).autoconnect()

    var body: some View {

        NavigationStack {

            List {

                if let error = store.storageError {
                    Section("儲存異常") {
                        Text(error)
                            .foregroundStyle(.red)
                    }
                }

                if store.tasks.isEmpty {

                    Section {
                        VStack(spacing: 16) {

                            Image(systemName: "ticket")
                                .font(.system(size: 48))
                                .foregroundStyle(.secondary)

                            Text("尚無購票任務")
                                .font(.headline)

                            Text("新增電影購票任務，管理開賣時間及釋出票監測設定。")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .multilineTextAlignment(.center)

                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 32)
                    }

                } else {

                    Section("購票任務（\(store.tasks.count) 組）") {

                        ForEach(store.tasks) { task in

                            taskRow(task)
                                .swipeActions(
                                    edge: .leading,
                                    allowsFullSwipe: false
                                ) {
                                    Button {
                                        editingTask = task
                                    } label: {
                                        Label(
                                            "編輯",
                                            systemImage: "pencil"
                                        )
                                    }
                                    .tint(.blue)
                                }

                        }
                        .onDelete { offsets in

                            let ids = offsets.map {
                                store.tasks[$0].id
                            }

                            for id in ids {
                                store.delete(id: id)
                            }
                        }
                    }
                }
            }
            .navigationTitle("購票任務")
            .toolbar {

                ToolbarItem(
                    placement: .navigationBarTrailing
                ) {
                    HStack {

                        EditButton()

                        Button {
                            showNewTask = true
                        } label: {
                            Image(systemName: "plus")
                        }
                        .accessibilityLabel("新增購票任務")
                    }
                }
            }
            .sheet(isPresented: $showNewTask) {

                BookingTaskEditorView(
                    isNew: true
                ) { task in
                    store.add(task)
                }
            }
            .sheet(item: $editingTask) { task in

                BookingTaskEditorView(
                    task: task,
                    isNew: false
                ) { updatedTask in
                    store.update(updatedTask)
                }
            }
            .sheet(item: $browserTask) { task in
                BookingBrowserView(cinema: task.cinema)
            }
            .onReceive(timer) { value in
                now = value
            }
        }
    }

    private func taskRow(
        _ task: BookingTask
    ) -> some View {

        VStack(alignment: .leading, spacing: 10) {

            HStack {

                Text(task.displayName)
                    .font(.headline)

                Spacer()

                Text(task.status.rawValue)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Text(
                "\(task.cinema.rawValue)｜\(task.ticketType) \(task.ticketCount) 張"
            )
            .font(.subheadline)

            if !task.location.isEmpty {
                Label(
                    task.location,
                    systemImage: "mappin.and.ellipse"
                )
                .font(.caption)
            }

            Label(
                task.ticketCount == 1
                ? "單人座位・不限制連號"
                : task.seatPreference,
                systemImage: "chair"
            )
            .font(.caption)

            Text(countdown(for: task))
                .font(.system(
                    size: 24,
                    weight: .bold,
                    design: .monospaced
                ))
                .foregroundStyle(.blue)

            Text(
                task.saleDate <= now
                ? "已到設定時間"
                : "等待開賣"
            )
            .font(.caption)
            .foregroundStyle(.secondary)

            Divider()

            if task.monitoring.enabled {

                Label(
                    "已設定監測・每 \(task.monitoring.intervalSeconds) 秒",
                    systemImage: "clock"
                )
                .font(.caption)
                .foregroundStyle(.secondary)

                Text("監測引擎尚未啟用")
                    .font(.caption2)
                    .foregroundStyle(.secondary)

            } else {

                Label(
                    "定期刷票：未啟用",
                    systemImage: "pause.circle"
                )
                .font(.caption)
                .foregroundStyle(.secondary)
            }

            Button {

                browserTask = task

            } label: {

                Label(
                    "開啟訂票瀏覽器",
                    systemImage: "ticket.fill"
                )
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
        }
        .padding(.vertical, 8)
    }

    private func countdown(
        for task: BookingTask
    ) -> String {

        let remaining = max(
            0,
            Int(task.saleDate.timeIntervalSince(now))
        )

        let days = remaining / 86400
        let hours = (remaining % 86400) / 3600
        let minutes = (remaining % 3600) / 60
        let seconds = remaining % 60

        return String(
            format: "%d天 %02d:%02d:%02d",
            days,
            hours,
            minutes,
            seconds
        )
    }
}
