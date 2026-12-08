import SwiftUI

struct BookingTaskEditorView: View {

    @Environment(\.dismiss)
    private var dismiss

    @State private var draft: BookingTask

    private let isNew: Bool
    private let onSave: (BookingTask) -> Void

    init(
        task: BookingTask = BookingTask(),
        isNew: Bool = true,
        onSave: @escaping (BookingTask) -> Void
    ) {
        _draft = State(initialValue: task)
        self.isNew = isNew
        self.onSave = onSave
    }

    var body: some View {

        NavigationStack {

            Form {

                Section("電影及影城") {

                    TextField(
                        "電影名稱",
                        text: $draft.movie
                    )

                    Picker(
                        "影城",
                        selection: $draft.cinema
                    ) {
                        ForEach(Cinema.allCases) { cinema in
                            Text(cinema.rawValue)
                                .tag(cinema)
                        }
                    }
                    .pickerStyle(.segmented)

                    LabeledContent(
                        "票種",
                        value: draft.ticketType
                    )

                    LabeledContent(
                        "購票張數",
                        value: "\(draft.ticketCount) 張"
                    )

                    TextField(
                        "優先影城據點",
                        text: $draft.location
                    )
                }

                Section("備選影城據點") {

                    ForEach(
                        draft.alternativeLocations.indices,
                        id: \.self
                    ) { index in

                        TextField(
                            "備選影城 \(index + 1)",
                            text: $draft.alternativeLocations[index]
                        )
                    }
                    .onDelete { offsets in
                        draft.alternativeLocations.remove(
                            atOffsets: offsets
                        )
                    }

                    Button {

                        draft.alternativeLocations.append("")

                    } label: {

                        Label(
                            "新增備選影城",
                            systemImage: "plus.circle"
                        )
                    }
                }

                Section("開賣時間") {

                    DatePicker(
                        "開賣日期與時間",
                        selection: $draft.saleDate
                    )
                }

                Section("電影場次") {

                    ForEach(
                        draft.preferredShowtimes.indices,
                        id: \.self
                    ) { index in

                        DatePicker(
                            "場次 \(index + 1)",
                            selection: $draft.preferredShowtimes[index]
                        )
                    }
                    .onDelete { offsets in
                        draft.preferredShowtimes.remove(
                            atOffsets: offsets
                        )
                    }

                    Button {

                        draft.preferredShowtimes.append(
                            Date().addingTimeInterval(86400)
                        )

                    } label: {

                        Label(
                            "新增備選場次",
                            systemImage: "plus.circle"
                        )
                    }
                }

                Section("座位偏好") {

                    if draft.ticketCount > 1 {

                        Picker(
                            "座位偏好",
                            selection: $draft.seatPreference
                        ) {

                            Text("中央偏後連號")
                                .tag("中央偏後連號")

                            Text("任意連號")
                                .tag("任意連號")

                            Text("不連號亦可")
                                .tag("不連號亦可")
                        }

                    } else {

                        LabeledContent(
                            "座位需求",
                            value: "單人座位"
                        )

                        Text("不需要判斷連號")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("電影特典") {

                    Toggle(
                        "特典優先",
                        isOn: $draft.bonusPriority
                    )

                    if draft.bonusPriority {

                        TextField(
                            "特典名稱及備註",
                            text: $draft.bonusNotes,
                            axis: .vertical
                        )
                        .lineLimit(3...6)
                    }
                }

                Section("任務優先順序") {

                    Picker(
                        "優先順序",
                        selection: $draft.priority
                    ) {

                        Text("高").tag(0)
                        Text("一般").tag(1)
                        Text("低").tag(2)
                    }
                    .pickerStyle(.segmented)
                }

                Section("定期刷票") {

                    NavigationLink {

                        MonitoringSettingsView(
                            settings: $draft.monitoring,
                            ticketCount: draft.ticketCount,
                            seatPreference: draft.seatPreference
                        )

                    } label: {

                        HStack {

                            Label(
                                "定期刷票設定",
                                systemImage: "clock.arrow.circlepath"
                            )

                            Spacer()

                            Text(
                                draft.monitoring.enabled
                                ? "已設定"
                                : "未啟用"
                            )
                            .foregroundStyle(.secondary)
                        }
                    }

                    if draft.monitoring.enabled {

                        LabeledContent(
                            "刷票間隔",
                            value: "\(draft.monitoring.intervalSeconds) 秒"
                        )

                        LabeledContent(
                            "監測時間",
                            value: "\(draft.monitoring.durationHours) 小時"
                        )

                        Text("監測引擎尚未啟用")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle(
                isNew ? "新增購票任務" : "編輯購票任務"
            )
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {

                ToolbarItem(placement: .cancellationAction) {

                    Button("取消") {
                        dismiss()
                    }
                }

                ToolbarItem(placement: .confirmationAction) {

                    Button("儲存") {
                        saveTask()
                    }
                    .disabled(
                        draft.movie.trimmingCharacters(
                            in: .whitespacesAndNewlines
                        ).isEmpty
                    )
                }
            }
        }
    }

    private func saveTask() {

        draft.movie = draft.movie.trimmingCharacters(
            in: .whitespacesAndNewlines
        )

        draft.location = draft.location.trimmingCharacters(
            in: .whitespacesAndNewlines
        )

        draft.alternativeLocations =
            draft.alternativeLocations
                .map {
                    $0.trimmingCharacters(
                        in: .whitespacesAndNewlines
                    )
                }
                .filter { !$0.isEmpty }

        draft.updatedAt = Date()

        onSave(draft)

        dismiss()
    }
}
