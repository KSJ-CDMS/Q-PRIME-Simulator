"use client";

import React, { useState } from "react";

import TopBar from "@/components/TopBar";
import CardsSection from "@/components/CardsSection";
import { SimpleSidebar } from "@/components/SimpleSidebar";
import TimeRangeSelector from "@/components/TimeRangeSelector";
import DataSourceSelector from "@/components/DataSourceSelector";
import SimpleTimelineChart from "@/components/SimpleTimelineChart";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";

import { DEFAULT_SCOPE } from "@/lib/sql";

export default function Home() {
    // the whole edge-cloud continuum, unless the user filters to one tier
    const [databaseLayer, setDatabaseLayer] = useState(DEFAULT_SCOPE);

    // central time-range state
    const defaultHours = 1; // default: Last 1 hour
    const now = new Date();
    const [timeRange, setTimeRange] = useState({
        hours: defaultHours,
        label: `Last ${defaultHours} hour`,
        start: new Date(now.getTime() - defaultHours * 60 * 60 * 1000),
        end: now,
    });

    return (
        <SidebarProvider
            style={{
                "--sidebar-width": "calc(var(--spacing) * 72)",
                "--header-height": "calc(var(--spacing) * 12)",
            }}
            defaultOpen={false}
        >
            {/* Sidebar */}
            <SimpleSidebar
                databaseLayer={databaseLayer}
                setDatabaseLayer={setDatabaseLayer}
                timeRange={timeRange} // Added this
                setTimeRange={setTimeRange} // Added this
            />

            {/* Main content */}
            <SidebarInset>
                <div className="md:block flex-1">
                    <div className="p-6 space-y-4">
                        {/* Top Bar */}
                        <TopBar />

                        {/* Controls */}
                        <div className="md:hidden">
                            <DataSourceSelector
                                databaseLayer={databaseLayer}
                                setDatabaseLayer={setDatabaseLayer}
                            />
                            <TimeRangeSelector
                                timeRange={timeRange}
                                setTimeRange={setTimeRange}
                            />
                        </div>

                        <div className="space-y-6 hidden md:block">
                            <CardsSection databaseLayer={databaseLayer} />
                        </div>

                        {/* Chart Section */}
                        <SimpleTimelineChart
                            databaseLayer={databaseLayer}
                            timeRange={timeRange}
                        />
                    </div>
                </div>
            </SidebarInset>
        </SidebarProvider>
    );
}
